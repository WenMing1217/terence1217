"""Data processors for TPD/QMS analysis.

This module contains the original core data-loading and processing classes,
kept separate from Flask route code for easier maintenance.
"""

import warnings
warnings.filterwarnings('ignore')

import csv
import re
import numpy as np
import pandas as pd
from scipy.signal import savgol_filter
from nptdms import TdmsFile



def _split_csv_line(s):
    return next(csv.reader([s]))


def _parse_mass_from_col(col):
    """Parse a mass value from Profile/Bar/MID QMS CSV column names.

    Compatible examples:
    - Profile/Bar: '1.00'
    - MID: 'Scan 1 : mass 1.00'
    """
    s = str(col).strip().strip('"')

    try:
        return float(s)
    except ValueError:
        pass

    m = re.search(
        r"mass\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)",
        s,
        flags=re.I
    )

    if m:
        return float(m.group(1))

    raise ValueError(f"Cannot parse mass value from column name: {col!r}")


class TPDDataProcessor:
    """TPD数据处理类"""
    
    def __init__(self):
        self.qms = None
        self.tem = None
        self.qmsT = None
        self.mass_keys = None
        self.saved_params = {}  # 存储每个质量保存的参数
        
    def load_qms(self, fname):
        """加载QMS数据 - 通用版本，兼容 Profile / Bar / MID 三种CSV格式"""
        try:
            with open(fname, newline="", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()

            # 读取开始时间
            row2 = _split_csv_line(lines[2])
            start_time_string = f"{row2[1]} {row2[3]}"
            start_time = pd.to_datetime(start_time_string)

            # 查找 Data 行；Data 的下一行是真正表头
            data_line_idx = None
            for i, line in enumerate(lines):
                cells = _split_csv_line(line)
                if cells and cells[0].strip().strip('"') == "Data":
                    data_line_idx = i
                    break

            if data_line_idx is None:
                raise ValueError("Cannot locate the data block: no 'Data' line found.")

            data_header_idx = data_line_idx + 1

            qms_raw = pd.read_csv(fname, skiprows=data_header_idx, header=0)
            qms_raw.dropna(axis=1, how="all", inplace=True)

            # 清理列名
            qms_raw.columns = [str(c).strip().strip('"') for c in qms_raw.columns]

            if "ms" not in qms_raw.columns:
                raise ValueError(f"Cannot find 'ms' column. Available columns are: {list(qms_raw.columns)}")

            # 时间索引
            time = start_time + pd.to_timedelta(
                pd.to_numeric(qms_raw["ms"], errors="coerce"),
                unit="ms"
            )

            # Profile/Bar: Cycle, Time, ms; MID: Time, ms
            meta_cols = {"Cycle", "Time", "ms"}
            signal_cols = [c for c in qms_raw.columns if c not in meta_cols]

            qms = qms_raw[signal_cols].copy()

            # 信号值转成数值
            qms = qms.apply(pd.to_numeric, errors="coerce")

            # 质量数列名统一转成 float
            qms.columns = [_parse_mass_from_col(c) for c in qms.columns]

            # 设置时间索引，并保持左上角为空
            qms.index = time
            qms.index.name = None
            qms.columns.name = None

            return qms
        except Exception as e:
            raise Exception(f"加载QMS文件失败: {str(e)}")

    def load_qms_profile(self, fname):
        """兼容旧接口名称；实际调用通用QMS读取函数。"""
        return self.load_qms(fname)
    
    def read_tdms_tem(self, filepath):
        """读取TDMS温度数据"""
        try:
            tdms_file = TdmsFile.read(filepath)
            group = tdms_file["Data"]
            time = group["time"][:]
            sample = group["sample"][:]
            shield = group["shield"][:]
            
            df = pd.DataFrame({
                'sample': sample,
                'shield': shield
            }, index=pd.to_datetime(time))
            
            df.index.name = None
            return df
        except Exception as e:
            raise Exception(f"加载温度文件失败: {str(e)}")
    
    def calc_qmsT(self, qms, tem):
        """温度插值"""
        qms_times = qms.index.view(np.int64).astype(np.float64)
        tem_times = tem.index.view(np.int64).astype(np.float64)
        tem_values = tem['sample'].values.astype(np.float64)
        
        if not np.all(np.diff(tem_times) > 0):
            sort_idx = np.argsort(tem_times)
            tem_times = tem_times[sort_idx]
            tem_values = tem_values[sort_idx]
        
        temps_interp = np.interp(qms_times, tem_times, tem_values)
        return temps_interp
    
    def load_data(self, qms_file, tem_file):
        """加载数据主函数"""
        self.qms = self.load_qms(qms_file)
        self.tem = self.read_tdms_tem(tem_file)
        self.qmsT = self.calc_qmsT(self.qms, self.tem)
        self.mass_keys = np.array(sorted(self.qms.columns))
        self.saved_params = {}  # 重置保存的参数
        
        # 验证数据
        if self.qms is None or self.tem is None or self.qmsT is None:
            raise Exception("数据加载失败")
        if len(self.qmsT) == 0:
            raise Exception("温度数据为空")
        
        return True
    
    def get_signal_for_mass(self, mass, smooth=False):
        """获取指定质量通道的信号（累加附近通道）"""
        idx = np.argmin(np.abs(self.mass_keys - mass))
        idx_range = np.arange(max(0, idx-2), min(len(self.mass_keys), idx+3))
        
        signal = np.zeros(len(self.qmsT), dtype=np.float64)
        for i in idx_range:
            col_data = self.qms[self.mass_keys[i]].values
            if col_data is not None:
                signal += np.nan_to_num(col_data, nan=0.0)
        
        if smooth and len(signal) >= 11:
            try:
                signal = savgol_filter(signal, window_length=11, polyorder=3)
            except:
                pass
        
        return signal


class MultiTempDataProcessor:
    """多温度数据处理器"""
    
    def __init__(self):
        self.datasets = {}  # {temp: {'qms': DataFrame, 'tem': DataFrame, 'qmsT': array, 'mass_keys': array}}
        self.saved_peaks = {}  # {temp: {'mass': mass, 'T_start': value, 'T_end': value, ...}}
        
    def add_dataset(self, temp_label, qms_file, tem_file):
        """添加一组数据"""
        try:
            # 创建临时处理器
            processor_temp = TPDDataProcessor()
            processor_temp.load_data(qms_file, tem_file)
            
            self.datasets[temp_label] = {
                'qms': processor_temp.qms,
                'tem': processor_temp.tem,
                'qmsT': processor_temp.qmsT,
                'mass_keys': processor_temp.mass_keys,
                'processor': processor_temp
            }
            return True
        except Exception as e:
            raise Exception(f"加载 {temp_label} 数据失败: {str(e)}")
    
    def get_signal_for_mass(self, temp_label, mass, smooth=False):
        """获取指定温度数据的信号"""
        dataset = self.datasets.get(temp_label)
        if not dataset:
            return None
        
        processor_temp = dataset['processor']
        return processor_temp.get_signal_for_mass(mass, smooth)
    
    def get_qmsT(self, temp_label):
        """获取温度数组"""
        dataset = self.datasets.get(temp_label)
        if not dataset:
            return None
        return dataset['qmsT']
    
    def save_peak_params(self, temp_label, mass, T_start, T_end, baseline_window, baseline_mode):
        """保存峰参数"""
        # 计算峰面积
        signal = self.get_signal_for_mass(temp_label, mass)
        T = self.get_qmsT(temp_label)
        
        if signal is None or T is None:
            return None
        
        # 计算基线
        baseline_values = []
        if baseline_mode in ['both', 'left']:
            mask_before = (T >= T_start - baseline_window) & (T < T_start)
            if np.sum(mask_before) > 0:
                baseline_values.append(np.mean(signal[mask_before]))
        
        if baseline_mode in ['both', 'right']:
            mask_after = (T > T_end) & (T <= T_end + baseline_window)
            if np.sum(mask_after) > 0:
                baseline_values.append(np.mean(signal[mask_after]))
        
        if len(baseline_values) > 0:
            baseline = np.mean(baseline_values)
        else:
            mask_peak = (T >= T_start) & (T <= T_end)
            if np.sum(mask_peak) > 0:
                baseline = np.min(signal[mask_peak])
            else:
                baseline = np.min(signal)
        
        # 计算峰面积
        mask_peak = (T >= T_start) & (T <= T_end)
        signal_corrected = signal - baseline
        signal_corrected[signal_corrected < 0] = 0
        
        if np.sum(mask_peak) >= 2:
            area = np.trapz(signal_corrected[mask_peak], T[mask_peak])
        else:
            area = 0
        
        params = {
            'temp_label': temp_label,
            'mass': mass,
            'T_start': T_start,
            'T_end': T_end,
            'baseline_window': baseline_window,
            'baseline_mode': baseline_mode,
            'area': float(area),
            'baseline': float(baseline),
            'method': 'standard'
        }
        
        self.saved_peaks[temp_label] = params
        return params
    
    def save_gaussian_peak_params(self, temp_label, mass, T_start, T_end, n_peaks, baseline_window, baseline_mode, fit_results, display_temp):
        """保存高斯拟合的峰参数"""
        params = {
            'temp_label': temp_label,
            'mass': mass,
            'T_start': T_start,
            'T_end': T_end,
            'baseline_window': baseline_window,
            'baseline_mode': baseline_mode,
            'n_peaks': n_peaks,
            'method': 'gaussian',
            'fit_results': fit_results,
            'area': float(fit_results.get('total_area', 0)),
            'baseline': float(fit_results.get('baseline', 0)),
            'display_temp': display_temp if display_temp else temp_label
        }
        self.saved_peaks[temp_label] = params
        return params



# Shared runtime state used by the route modules.
processor = TPDDataProcessor()
temp_files = {}
multi_processor = MultiTempDataProcessor()
