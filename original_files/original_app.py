from flask import Flask, render_template, request, jsonify, send_file
from flask_cors import CORS
import os
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from scipy.integrate import cumulative_trapezoid
from scipy.signal import savgol_filter, find_peaks, peak_widths
from scipy.optimize import curve_fit
from nptdms import TdmsFile
import io
import base64
from pathlib import Path
import tempfile
import warnings
warnings.filterwarnings('ignore')

app = Flask(__name__)
CORS(app)
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024

# 设置matplotlib中文字体
plt.rcParams['font.sans-serif'] = ['SimHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False

class TPDDataProcessor:
    """TPD数据处理类"""
    
    def __init__(self):
        self.qms = None
        self.tem = None
        self.qmsT = None
        self.mass_keys = None
        self.saved_params = {}  # 存储每个质量保存的参数
        
    def load_qms_profile(self, fname):
        """加载QMS数据 - Profile模式"""
        try:
            with open(fname, 'r', encoding='utf-8') as f:
                line = f.readlines()
            
            numOfHeaderLines = int(line[1].split(sep=',')[1])
            start_time_string = line[2].split(sep=',')[1] + ' ' + line[2].split(sep=',')[3]
            start_time = pd.to_datetime(start_time_string)
            
            start_mass = float(line[6].split(sep=',')[4])
            end_mass = float(line[6].split(sep=',')[5])
            mass_increment = float(line[6].split(sep=',')[6])
            mass = np.float32(np.arange(start_mass, end_mass + mass_increment, mass_increment))
            
            qms_profile = pd.read_csv(fname, skiprows=numOfHeaderLines, header=1)
            time = start_time + pd.to_timedelta(qms_profile['ms'].values, unit='ms')
            qms = qms_profile.iloc[:, 3:].set_index(time)
            qms.columns = mass
            
            qms = qms.apply(pd.to_numeric, errors='coerce').fillna(0)
            
            return qms
        except Exception as e:
            raise Exception(f"加载QMS文件失败: {str(e)}")
    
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
        self.qms = self.load_qms_profile(qms_file)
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

processor = TPDDataProcessor()
temp_files = {}

# 在现有的 TPDDataProcessor 类后面添加新的类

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

multi_processor = MultiTempDataProcessor()

# ==================== 多温度对比路由 ====================

@app.route('/add_multitemp_dataset', methods=['POST'])
def add_multitemp_dataset():
    """添加多温度数据集"""
    try:
        temp_label = request.form.get('temp_label')
        qms_file = request.files.get('qms_file')
        tem_file = request.files.get('tem_file')
        
        if not temp_label or not qms_file or not tem_file:
            return jsonify({'error': '请提供温度标签和两个文件'}), 400
        
        # 保存临时文件
        with tempfile.NamedTemporaryFile(delete=False, suffix='.csv') as tmp_qms:
            qms_file.save(tmp_qms.name)
            qms_path = tmp_qms.name
        
        with tempfile.NamedTemporaryFile(delete=False, suffix='.tdms') as tmp_tem:
            tem_file.save(tmp_tem.name)
            tem_path = tmp_tem.name
        
        # 添加数据集
        multi_processor.add_dataset(temp_label, qms_path, tem_path)
        
        # 获取基本信息
        qmsT = multi_processor.get_qmsT(temp_label)
        temp_range = {
            'min': float(np.min(qmsT)),
            'max': float(np.max(qmsT))
        }
        
        return jsonify({
            'success': True,
            'temp_label': temp_label,
            'temp_range': temp_range,
            'datasets': list(multi_processor.datasets.keys())
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/get_multitemp_datasets', methods=['GET'])
def get_multitemp_datasets():
    """获取所有已添加的数据集"""
    return jsonify({
        'success': True,
        'datasets': list(multi_processor.datasets.keys()),
        'saved_peaks': multi_processor.saved_peaks
    })

@app.route('/preview_multitemp_peak', methods=['POST'])
def preview_multitemp_peak():
    """预览多温度数据的峰"""
    try:
        data = request.json
        temp_label = data.get('temp_label')
        mass = data.get('mass', 28)
        T_start = data.get('T_start', 100)
        T_end = data.get('T_end', 300)
        baseline_window = data.get('baseline_window', 20)
        baseline_mode = data.get('baseline_mode', 'both')
        
        signal = multi_processor.get_signal_for_mass(temp_label, mass)
        T = multi_processor.get_qmsT(temp_label)
        
        if signal is None or T is None:
            return jsonify({'error': f'未找到数据集 {temp_label}'}), 400
        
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
        
        # 绘图
        fig, ax = plt.subplots(figsize=(10, 6))
        
        ax.plot(T, signal, 'b-', linewidth=1.5, label=f'{temp_label} - Mass {mass}')
        ax.axvspan(T_start, T_end, alpha=0.3, color='green', label='Peak region')
        
        if baseline_mode in ['both', 'left']:
            ax.axvspan(T_start - baseline_window, T_start, alpha=0.2, color='orange', label='Baseline region')
        if baseline_mode in ['both', 'right']:
            ax.axvspan(T_end, T_end + baseline_window, alpha=0.2, color='orange')
        
        ax.axhline(y=baseline, color='red', linestyle='--', label=f'Baseline = {baseline:.2e}')
        
        ax.set_xlabel('Temperature (K)', fontsize=12)
        ax.set_ylabel('Intensity', fontsize=12)
        ax.set_title(f'TPD Analysis - {temp_label} (Mass {mass})', fontsize=14)
        ax.grid(True, alpha=0.3)
        ax.legend(loc='best')
        
        text_str = f'Peak Area = {area:.4e}\nBaseline = {baseline:.4e}\nBaseline mode: {baseline_mode}'
        ax.text(0.02, 0.95, text_str, transform=ax.transAxes, fontsize=10,
                verticalalignment='top', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.5))
        
        plt.tight_layout()
        img_base64 = fig_to_base64(fig)
        
        return jsonify({
            'success': True,
            'image': img_base64,
            'area': area,
            'baseline': baseline
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/save_multitemp_peak', methods=['POST'])
def save_multitemp_peak():
    """保存多温度数据的峰参数"""
    try:
        data = request.json
        temp_label = data.get('temp_label')
        mass = data.get('mass', 28)
        T_start = data.get('T_start', 100)
        T_end = data.get('T_end', 300)
        baseline_window = data.get('baseline_window', 20)
        baseline_mode = data.get('baseline_mode', 'both')
        display_temp = data.get('display_temp')  # 用户输入的显示温度
        
        params = multi_processor.save_peak_params(temp_label, mass, T_start, T_end, baseline_window, baseline_mode)
        
        if params:
            params['display_temp'] = display_temp if display_temp else temp_label
            
            return jsonify({
                'success': True,
                'saved_peak': params,
                'all_saved': multi_processor.saved_peaks
            })
        else:
            return jsonify({'error': '保存失败'}), 400
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/preview_multitemp_gaussian', methods=['POST'])
def preview_multitemp_gaussian():
    """预览多温度数据的高斯拟合峰 - 带基线选择"""
    try:
        data = request.json
        temp_label = data.get('temp_label')
        mass = data.get('mass', 28)
        T_start = data.get('T_start', 100)
        T_end = data.get('T_end', 300)
        n_peaks = data.get('n_peaks', 1)
        baseline_window = data.get('baseline_window', 20)
        baseline_mode = data.get('baseline_mode', 'both')
        
        signal = multi_processor.get_signal_for_mass(temp_label, mass)
        T = multi_processor.get_qmsT(temp_label)
        
        if signal is None or T is None:
            return jsonify({'error': f'未找到数据集 {temp_label}'}), 400
        
        # 截取拟合区间
        mask_fit = (T >= T_start) & (T <= T_end)
        T_fit = T[mask_fit]
        y_fit = signal[mask_fit]
        
        if len(T_fit) < 10:
            return jsonify({'error': '拟合区间内数据点太少'}), 400
        
        # ========== 计算基线（与单峰分析一致）==========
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
        
        # 扣除基线后的信号用于拟合
        y_fit_corrected = y_fit - baseline
        y_fit_corrected[y_fit_corrected < 0] = 0
        
        # 自动查找峰值
        peaks, properties = find_peaks(y_fit_corrected, height=np.max(y_fit_corrected) * 0.1 if np.max(y_fit_corrected) > 0 else 0)
        
        # 准备初始参数
        initial_params = []
        bounds_lower = []
        bounds_upper = []
        
        if len(peaks) >= n_peaks:
            peak_heights = properties['peak_heights']
            top_indices = np.argsort(peak_heights)[-n_peaks:]
            peaks_sorted = np.sort(peaks[top_indices])
            for i in range(n_peaks):
                peak_idx = peaks_sorted[i]
                amp = y_fit_corrected[peak_idx]
                center = T_fit[peak_idx]
                sigma = (T_end - T_start) / (n_peaks * 8)
                initial_params.extend([amp, center, sigma])
                bounds_lower.extend([0, T_start, 1])
                bounds_upper.extend([np.max(y_fit_corrected) * 2, T_end, (T_end - T_start) / 2])
        else:
            step = (T_end - T_start) / (n_peaks + 1)
            max_amp = np.max(y_fit_corrected) if np.max(y_fit_corrected) > 0 else 1
            for i in range(n_peaks):
                center = T_start + (i + 1) * step
                amp = max_amp / n_peaks
                sigma = (T_end - T_start) / (n_peaks * 6)
                initial_params.extend([amp, center, sigma])
                bounds_lower.extend([0, T_start, 1])
                bounds_upper.extend([max_amp * 2, T_end, (T_end - T_start) / 2])
        
        # 定义拟合函数（不包含基线）
        def fit_func(x, *params):
            n = n_peaks
            y = np.zeros_like(x)
            for i in range(n):
                amp = params[3*i]
                center = params[3*i + 1]
                sigma = params[3*i + 2]
                y += amp * np.exp(-(x - center)**2 / (2 * sigma**2))
            return y
        
        try:
            # 执行拟合
            popt, pcov = curve_fit(fit_func, T_fit, y_fit_corrected, 
                                   p0=initial_params, 
                                   bounds=(bounds_lower, bounds_upper),
                                   maxfev=10000)
            
            y_fitted = fit_func(T_fit, *popt)
            
            # 计算各峰面积
            individual_areas = []
            for i in range(n_peaks):
                amp = popt[3*i]
                sigma = popt[3*i + 2]
                area = amp * sigma * np.sqrt(2 * np.pi)
                individual_areas.append(area)
            
            total_area = np.trapz(y_fitted, T_fit)
            
            # 计算R²
            ss_res = np.sum((y_fit_corrected - y_fitted)**2)
            ss_tot = np.sum((y_fit_corrected - np.mean(y_fit_corrected))**2)
            r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0
            
            # 绘图
            fig, axes = plt.subplots(1, 2, figsize=(14, 6))
            
            ax1 = axes[0]
            ax1.plot(T_fit, y_fit_corrected, 'bo-', linewidth=1.5, label='Original Data (baseline subtracted)', 
                    markersize=4, alpha=0.7)
            ax1.plot(T_fit, y_fitted, 'r-', linewidth=2, label=f'Gaussian Fit (R²={r2:.4f})')
            
            colors = ['green', 'orange', 'purple', 'brown', 'pink', 'gray', 'olive', 'cyan']
            for i in range(n_peaks):
                amp = popt[3*i]
                center = popt[3*i + 1]
                sigma = popt[3*i + 2]
                y_component = amp * np.exp(-(T_fit - center)**2 / (2 * sigma**2))
                ax1.plot(T_fit, y_component, '--', 
                        color=colors[i % len(colors)], linewidth=1.5, 
                        label=f'Peak {i+1}: {center:.1f}K')
            
            ax1.axvspan(T_start, T_end, alpha=0.2, color='gray', label='Fit Region')
            ax1.axhline(y=0, color='black', linewidth=0.5, alpha=0.3)
            ax1.set_xlabel('Temperature (K)', fontsize=12)
            ax1.set_ylabel('Intensity (baseline subtracted)', fontsize=12)
            ax1.set_title(f'Gaussian Fit - {temp_label} Mass {mass} ({n_peaks} peaks)', fontsize=12)
            ax1.legend(loc='best', fontsize=8)
            ax1.grid(True, alpha=0.3)
            
            ax2 = axes[1]
            cum_original = cumulative_trapezoid(y_fit_corrected, T_fit, initial=0)
            cum_fitted = cumulative_trapezoid(y_fitted, T_fit, initial=0)
            ax2.plot(T_fit, cum_original, 'bo-', linewidth=1.5, label='Original', alpha=0.7, markersize=3)
            ax2.plot(T_fit, cum_fitted, 'r-', linewidth=2, label='Gaussian Fit')
            
            for i in range(n_peaks):
                amp = popt[3*i]
                center = popt[3*i + 1]
                sigma = popt[3*i + 2]
                y_comp = amp * np.exp(-(T_fit - center)**2 / (2 * sigma**2))
                cum_comp = cumulative_trapezoid(y_comp, T_fit, initial=0)
                ax2.plot(T_fit, cum_comp, '--', color=colors[i % len(colors)], linewidth=1, label=f'Peak {i+1}')
            
            ax2.set_xlabel('Temperature (K)', fontsize=12)
            ax2.set_ylabel('Cumulative Desorption', fontsize=12)
            ax2.set_title('Cumulative Integration', fontsize=12)
            ax2.legend(loc='best', fontsize=7)
            ax2.grid(True, alpha=0.3)
            
            plt.tight_layout()
            img_base64 = fig_to_base64(fig)
            
            peaks_info = []
            for i in range(n_peaks):
                peaks_info.append({
                    'peak_num': i + 1,
                    'center': float(popt[3*i + 1]),
                    'sigma': float(popt[3*i + 2]),
                    'area': float(individual_areas[i]),
                    'fwhm': float(2.355 * popt[3*i + 2])
                })
            
            return jsonify({
                'success': True,
                'image': img_base64,
                'n_peaks': n_peaks,
                'baseline': float(baseline),
                'total_area': float(total_area),
                'r2': float(r2),
                'peaks': peaks_info
            })
            
        except Exception as e:
            return jsonify({'error': f'拟合失败: {str(e)}'}), 400
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/save_multitemp_gaussian', methods=['POST'])
def save_multitemp_gaussian():
    """保存多温度数据的高斯拟合结果"""
    try:
        data = request.json
        temp_label = data.get('temp_label')
        mass = data.get('mass', 28)
        T_start = data.get('T_start', 100)
        T_end = data.get('T_end', 300)
        n_peaks = data.get('n_peaks', 1)
        baseline_window = data.get('baseline_window', 20)
        baseline_mode = data.get('baseline_mode', 'both')
        display_temp = data.get('display_temp')
        fit_results = data.get('fit_results', {})
        
        params = multi_processor.save_gaussian_peak_params(temp_label, mass, T_start, T_end, n_peaks, baseline_window, baseline_mode, fit_results, display_temp)
        
        return jsonify({
            'success': True,
            'saved_peak': params,
            'all_saved': multi_processor.saved_peaks
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/delete_multitemp_peak', methods=['POST'])
def delete_multitemp_peak():
    """删除多温度数据中保存的峰"""
    try:
        data = request.json
        temp_label = data.get('temp_label')
        
        if temp_label in multi_processor.saved_peaks:
            del multi_processor.saved_peaks[temp_label]
        
        return jsonify({
            'success': True,
            'saved_peaks': multi_processor.saved_peaks
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/clear_multitemp_all', methods=['POST'])
def clear_multitemp_all():
    """清空所有多温度数据"""
    try:
        multi_processor.datasets = {}
        multi_processor.saved_peaks = {}
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/compare_multitemp_results', methods=['POST'])
def compare_multitemp_results():
    """对比所有保存的多温度数据结果"""
    try:
        if len(multi_processor.saved_peaks) == 0:
            return jsonify({'error': '没有已保存的峰数据'}), 400
        
        results = list(multi_processor.saved_peaks.values())
        
        def get_sort_key(item):
            display_temp = item.get('display_temp', item.get('temp_label', ''))
            try:
                return float(display_temp)
            except (ValueError, TypeError):
                return float('inf')
        
        results.sort(key=get_sort_key)
        
        labels = []
        areas = []
        for r in results:
            label_val = r.get('display_temp', r.get('temp_label', ''))
            try:
                num_val = float(label_val)
                labels.append(f"{num_val}K")
            except (ValueError, TypeError):
                labels.append(str(label_val))
            areas.append(float(r.get('area', 0)))
        
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
        
        x = np.arange(len(labels))
        
        bars1 = ax1.bar(x, areas, color='steelblue', alpha=0.7)
        ax1.set_xlabel('Irradiation Temperature (K)', fontsize=12)
        ax1.set_ylabel('Peak Area', fontsize=12)
        ax1.set_title('Peak Area vs Irradiation Temperature', fontsize=14)
        ax1.set_xticks(x)
        ax1.set_xticklabels(labels, rotation=45)
        ax1.grid(True, alpha=0.3, axis='y')
        
        if areas:
            max_area = max(areas) if areas else 1
            for i, (bar, area) in enumerate(zip(bars1, areas)):
                ax1.text(bar.get_x() + bar.get_width()/2, bar.get_height() + max_area * 0.02,
                        f'{area:.2e}', ha='center', va='bottom', fontsize=9, rotation=45)
        
        bars2 = ax2.bar(x, areas, color='coral', alpha=0.7)
        ax2.set_yscale('log')
        ax2.set_xlabel('Irradiation Temperature (K)', fontsize=12)
        ax2.set_ylabel('Peak Area (log scale)', fontsize=12)
        ax2.set_title('Peak Area vs Irradiation Temperature (Log Scale)', fontsize=14)
        ax2.set_xticks(x)
        ax2.set_xticklabels(labels, rotation=45)
        ax2.grid(True, alpha=0.3, axis='y')
        
        plt.tight_layout()
        img_base64 = fig_to_base64(fig)
        
        clean_results = []
        for r in results:
            clean_results.append({
                'temp_label': str(r.get('temp_label', '')),
                'display_temp': str(r.get('display_temp', r.get('temp_label', ''))),
                'mass': float(r.get('mass', 0)),
                'area': float(r.get('area', 0)),
                'method': r.get('method', 'standard'),
                'T_start': float(r.get('T_start', 0)),
                'T_end': float(r.get('T_end', 0))
            })
        
        return jsonify({
            'success': True,
            'image': img_base64,
            'results': clean_results
        })
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

# ==================== 高斯拟合路由 ====================

@app.route('/gaussian_fit_preview', methods=['POST'])
def gaussian_fit_preview():
    """预览高斯拟合结果 - 带基线选择"""
    try:
        data = request.json
        mass = data.get('mass', 28)
        T_start = data.get('T_start', 100)
        T_end = data.get('T_end', 300)
        n_peaks = data.get('n_peaks', 1)
        baseline_window = data.get('baseline_window', 20)
        baseline_mode = data.get('baseline_mode', 'both')
        
        signal = processor.get_signal_for_mass(mass)
        T = processor.qmsT
        
        # 截取拟合区间
        mask_fit = (T >= T_start) & (T <= T_end)
        T_fit = T[mask_fit]
        y_fit = signal[mask_fit]
        
        if len(T_fit) < 10:
            return jsonify({'error': '拟合区间内数据点太少'}), 400
        
        # ========== 计算基线（与单峰分析一致）==========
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
        
        # 扣除基线后的信号用于拟合
        y_fit_corrected = y_fit - baseline
        y_fit_corrected[y_fit_corrected < 0] = 0
        
        # 自动查找峰值
        peaks, properties = find_peaks(y_fit_corrected, height=np.max(y_fit_corrected) * 0.1 if np.max(y_fit_corrected) > 0 else 0)
        
        # 准备初始参数
        initial_params = []
        bounds_lower = []
        bounds_upper = []
        
        if len(peaks) >= n_peaks:
            peak_heights = properties['peak_heights']
            top_indices = np.argsort(peak_heights)[-n_peaks:]
            peaks_sorted = np.sort(peaks[top_indices])
            for i in range(n_peaks):
                peak_idx = peaks_sorted[i]
                amp = y_fit_corrected[peak_idx]
                center = T_fit[peak_idx]
                sigma = (T_end - T_start) / (n_peaks * 8)
                initial_params.extend([amp, center, sigma])
                bounds_lower.extend([0, T_start, 1])
                bounds_upper.extend([np.max(y_fit_corrected) * 2, T_end, (T_end - T_start) / 2])
        else:
            step = (T_end - T_start) / (n_peaks + 1)
            max_amp = np.max(y_fit_corrected) if np.max(y_fit_corrected) > 0 else 1
            for i in range(n_peaks):
                center = T_start + (i + 1) * step
                amp = max_amp / n_peaks
                sigma = (T_end - T_start) / (n_peaks * 6)
                initial_params.extend([amp, center, sigma])
                bounds_lower.extend([0, T_start, 1])
                bounds_upper.extend([max_amp * 2, T_end, (T_end - T_start) / 2])
        
        # 定义拟合函数（不包含基线）
        def fit_func(x, *params):
            n = n_peaks
            y = np.zeros_like(x)
            for i in range(n):
                amp = params[3*i]
                center = params[3*i + 1]
                sigma = params[3*i + 2]
                y += amp * np.exp(-(x - center)**2 / (2 * sigma**2))
            return y
        
        try:
            # 执行拟合
            popt, pcov = curve_fit(fit_func, T_fit, y_fit_corrected, 
                                   p0=initial_params, 
                                   bounds=(bounds_lower, bounds_upper),
                                   maxfev=10000)
            
            y_fitted = fit_func(T_fit, *popt)
            
            # 计算各峰面积
            individual_areas = []
            for i in range(n_peaks):
                amp = popt[3*i]
                sigma = popt[3*i + 2]
                area = amp * sigma * np.sqrt(2 * np.pi)
                individual_areas.append(area)
            
            total_area = np.trapz(y_fitted, T_fit)
            
            # 计算R²
            ss_res = np.sum((y_fit_corrected - y_fitted)**2)
            ss_tot = np.sum((y_fit_corrected - np.mean(y_fit_corrected))**2)
            r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0
            
            # 绘图
            fig, axes = plt.subplots(1, 2, figsize=(14, 6))
            
            ax1 = axes[0]
            ax1.plot(T_fit, y_fit_corrected, 'bo-', linewidth=1.5, label='Original Data (baseline subtracted)', 
                    markersize=4, alpha=0.7)
            ax1.plot(T_fit, y_fitted, 'r-', linewidth=2, label=f'Gaussian Fit (R²={r2:.4f})')
            
            colors = ['green', 'orange', 'purple', 'brown', 'pink', 'gray', 'olive', 'cyan']
            for i in range(n_peaks):
                amp = popt[3*i]
                center = popt[3*i + 1]
                sigma = popt[3*i + 2]
                y_component = amp * np.exp(-(T_fit - center)**2 / (2 * sigma**2))
                ax1.plot(T_fit, y_component, '--', 
                        color=colors[i % len(colors)], linewidth=1.5, 
                        label=f'Peak {i+1}: {center:.1f}K')
            
            ax1.axvspan(T_start, T_end, alpha=0.2, color='gray', label='Fit Region')
            ax1.axhline(y=0, color='black', linewidth=0.5, alpha=0.3)
            ax1.set_xlabel('Temperature (K)', fontsize=12)
            ax1.set_ylabel('Intensity (baseline subtracted)', fontsize=12)
            ax1.set_title(f'Gaussian Fit - Mass {mass} ({n_peaks} peaks)', fontsize=12)
            ax1.legend(loc='best', fontsize=8)
            ax1.grid(True, alpha=0.3)
            
            ax2 = axes[1]
            cum_original = cumulative_trapezoid(y_fit_corrected, T_fit, initial=0)
            cum_fitted = cumulative_trapezoid(y_fitted, T_fit, initial=0)
            ax2.plot(T_fit, cum_original, 'bo-', linewidth=1.5, label='Original', alpha=0.7, markersize=3)
            ax2.plot(T_fit, cum_fitted, 'r-', linewidth=2, label='Gaussian Fit')
            
            for i in range(n_peaks):
                amp = popt[3*i]
                center = popt[3*i + 1]
                sigma = popt[3*i + 2]
                y_comp = amp * np.exp(-(T_fit - center)**2 / (2 * sigma**2))
                cum_comp = cumulative_trapezoid(y_comp, T_fit, initial=0)
                ax2.plot(T_fit, cum_comp, '--', color=colors[i % len(colors)], linewidth=1, label=f'Peak {i+1}')
            
            ax2.set_xlabel('Temperature (K)', fontsize=12)
            ax2.set_ylabel('Cumulative Desorption', fontsize=12)
            ax2.set_title('Cumulative Integration', fontsize=12)
            ax2.legend(loc='best', fontsize=7)
            ax2.grid(True, alpha=0.3)
            
            plt.tight_layout()
            img_base64 = fig_to_base64(fig)
            
            peaks_info = []
            for i in range(n_peaks):
                peaks_info.append({
                    'peak_num': i + 1,
                    'center': float(popt[3*i + 1]),
                    'sigma': float(popt[3*i + 2]),
                    'area': float(individual_areas[i]),
                    'fwhm': float(2.355 * popt[3*i + 2]),
                    'amp': float(popt[3*i])
                })
            
            return jsonify({
                'success': True,
                'image': img_base64,
                'n_peaks': n_peaks,
                'baseline': float(baseline),
                'total_area': float(total_area),
                'r2': float(r2),
                'peaks': peaks_info
            })
            
        except Exception as e:
            return jsonify({'error': f'拟合失败: {str(e)}'}), 400
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/save_gaussian_peak', methods=['POST'])
def save_gaussian_peak():
    """保存高斯拟合的峰参数到批量分析"""
    try:
        data = request.json
        mass = data.get('mass', 28)
        T_start = data.get('T_start', 100)
        T_end = data.get('T_end', 300)
        n_peaks = data.get('n_peaks', 1)
        baseline_window = data.get('baseline_window', 20)
        baseline_mode = data.get('baseline_mode', 'both')
        fit_results = data.get('fit_results', {})
        
        key = f'gaussian_{mass}_{T_start}_{T_end}'
        processor.saved_params[key] = {
            'mass': mass,
            'T_start': T_start,
            'T_end': T_end,
            'baseline_window': baseline_window,
            'baseline_mode': baseline_mode,
            'n_peaks': n_peaks,
            'method': 'gaussian',
            'area': float(fit_results.get('total_area', 0)),
            'baseline': float(fit_results.get('baseline', 0)),
            'r2': float(fit_results.get('r2', 0)),
            'peaks': fit_results.get('peaks', [])
        }
        
        return jsonify({
            'success': True,
            'saved_masses': list(processor.saved_params.keys()),
            'total_saved': len(processor.saved_params)
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ==================== 手动高斯拟合路由 ====================

@app.route('/auto_detect_peaks', methods=['POST'])
def auto_detect_peaks():
    """自动检测峰位置"""
    try:
        data = request.json
        mass = data.get('mass', 28)
        T_start = data.get('T_start', 100)
        T_end = data.get('T_end', 300)
        baseline_window = data.get('baseline_window', 20)
        baseline_mode = data.get('baseline_mode', 'both')
        
        signal = processor.get_signal_for_mass(mass)
        T = processor.qmsT
        
        # 截取区间
        mask = (T >= T_start) & (T <= T_end)
        T_fit = T[mask]
        y_fit = signal[mask]
        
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
            baseline = np.min(y_fit)
        
        y_corrected = y_fit - baseline
        y_corrected[y_corrected < 0] = 0
        
        # 检测峰值
        peaks, properties = find_peaks(y_corrected, 
                                       height=np.max(y_corrected) * 0.1 if np.max(y_corrected) > 0 else 0,
                                       distance=5)
        
        detected_peaks = []
        for i, peak_idx in enumerate(peaks):
            detected_peaks.append({
                'center': float(T_fit[peak_idx]),
                'height': float(y_corrected[peak_idx]),
                'width': float((T_end - T_start) / 20)  # 初始估计宽度
            })
        
        return jsonify({
            'success': True,
            'baseline': float(baseline),
            'peaks': detected_peaks,
            'temperatures': T_fit.tolist(),
            'intensities': y_fit.tolist(),
            'corrected_intensities': y_corrected.tolist()
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/gaussian_fit_manual', methods=['POST'])
def gaussian_fit_manual():
    """手动指定参数的高斯拟合 - 修复峰高传递问题"""
    try:
        data = request.json
        mass = data.get('mass', 28)
        T_start = data.get('T_start', 100)
        T_end = data.get('T_end', 300)
        baseline_window = data.get('baseline_window', 20)
        baseline_mode = data.get('baseline_mode', 'both')
        
        # 用户手动输入的峰参数 - 确保正确解析数值（支持科学计数法）
        peak_centers = data.get('peak_centers', [])
        peak_amplitudes = data.get('peak_amplitudes', [])
        peak_sigmas = data.get('peak_sigmas', [])
        
        # 确保所有值都是float类型，支持科学计数法字符串
        peak_centers = [float(x) for x in peak_centers]
        peak_amplitudes = [float(x) for x in peak_amplitudes]
        peak_sigmas = [float(x) for x in peak_sigmas]
        
        n_peaks = len(peak_centers)
        
        if n_peaks == 0:
            return jsonify({'error': '请至少添加一个峰'}), 400
        
        signal = processor.get_signal_for_mass(mass)
        T = processor.qmsT
        
        # 截取区间
        mask_fit = (T >= T_start) & (T <= T_end)
        T_fit = T[mask_fit]
        y_fit = signal[mask_fit]
        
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
            baseline = np.min(y_fit)
        
        y_fit_corrected = y_fit - baseline
        y_fit_corrected[y_fit_corrected < 0] = 0
        
        max_y = np.max(y_fit_corrected) if np.max(y_fit_corrected) > 0 else 1
        
        # 构建初始参数和边界 - 放宽边界限制以支持小数值
        initial_params = []
        bounds_lower = []
        bounds_upper = []
        
        for i in range(n_peaks):
            # 确保参数有效
            amp = peak_amplitudes[i] if peak_amplitudes[i] > 0 else max_y / n_peaks
            center = max(T_start, min(T_end, peak_centers[i]))
            sigma = max(1, min((T_end - T_start), peak_sigmas[i] if peak_sigmas[i] > 0 else (T_end - T_start) / (n_peaks * 3)))
            
            initial_params.extend([amp, center, sigma])
            # 放宽边界：amplitude可以从0到10倍最大值
            bounds_lower.extend([0, T_start, 0.5])
            bounds_upper.extend([max_y * 10, T_end, (T_end - T_start)])
        
        def fit_func(x, *params):
                    y = np.zeros_like(x)
                    for i in range(n_peaks):
                        amp = params[3*i]
                        center = params[3*i + 1]
                        sigma = params[3*i + 2]
                        y += amp * np.exp(-(x - center)**2 / (2 * sigma**2))
                    return y
        
        try:
            # 【修复点】：手动模式下，直接使用用户输入的参数作为最终参数，跳过自动拟合
            popt = initial_params
            
            y_fitted = fit_func(T_fit, *popt)
            
            # 计算各峰面积
            individual_areas = []
            peaks_info = []
            colors = ['green', 'orange', 'purple', 'brown', 'pink', 'gray', 'olive', 'cyan']
            
            for i in range(n_peaks):
                amp = popt[3*i]
                center = popt[3*i + 1]
                sigma = popt[3*i + 2]
                area = amp * sigma * np.sqrt(2 * np.pi)
                individual_areas.append(area)
                peaks_info.append({
                    'peak_num': i + 1,
                    'center': float(center),
                    'sigma': float(sigma),
                    'area': float(area),
                    'fwhm': float(2.355 * sigma),
                    'amp': float(amp)
                })
            
            total_area = np.trapz(y_fitted, T_fit)
            
            ss_res = np.sum((y_fit_corrected - y_fitted)**2)
            ss_tot = np.sum((y_fit_corrected - np.mean(y_fit_corrected))**2)
            r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0
            
            # 绘图
            fig, axes = plt.subplots(1, 2, figsize=(14, 6))
            
            ax1 = axes[0]
            ax1.plot(T_fit, y_fit_corrected, 'bo-', linewidth=1.5, 
                    label='Original Data (baseline subtracted)', 
                    markersize=4, alpha=0.7)
            ax1.plot(T_fit, y_fitted, 'r-', linewidth=2, label=f'Gaussian Fit (R²={r2:.4f})')
            
            for i in range(n_peaks):
                amp = popt[3*i]
                center = popt[3*i + 1]
                sigma = popt[3*i + 2]
                y_component = amp * np.exp(-(T_fit - center)**2 / (2 * sigma**2))
                ax1.plot(T_fit, y_component, '--', 
                        color=colors[i % len(colors)], linewidth=1.5, 
                        label=f'Peak {i+1}: {center:.1f}K')
            
            ax1.axvspan(T_start, T_end, alpha=0.2, color='gray', label='Fit Region')
            ax1.axhline(y=0, color='black', linewidth=0.5, alpha=0.3)
            ax1.set_xlabel('Temperature (K)', fontsize=12)
            ax1.set_ylabel('Intensity (baseline subtracted)', fontsize=12)
            ax1.set_title(f'Manual Gaussian Fit - Mass {mass} ({n_peaks} peaks)', fontsize=12)
            ax1.legend(loc='best', fontsize=8)
            ax1.grid(True, alpha=0.3)
            
            ax2 = axes[1]
            cum_original = cumulative_trapezoid(y_fit_corrected, T_fit, initial=0)
            cum_fitted = cumulative_trapezoid(y_fitted, T_fit, initial=0)
            ax2.plot(T_fit, cum_original, 'bo-', linewidth=1.5, label='Original', alpha=0.7, markersize=3)
            ax2.plot(T_fit, cum_fitted, 'r-', linewidth=2, label='Gaussian Fit')
            
            for i in range(n_peaks):
                amp = popt[3*i]
                center = popt[3*i + 1]
                sigma = popt[3*i + 2]
                y_comp = amp * np.exp(-(T_fit - center)**2 / (2 * sigma**2))
                cum_comp = cumulative_trapezoid(y_comp, T_fit, initial=0)
                ax2.plot(T_fit, cum_comp, '--', color=colors[i % len(colors)], linewidth=1, label=f'Peak {i+1}')
            
            ax2.set_xlabel('Temperature (K)', fontsize=12)
            ax2.set_ylabel('Cumulative Desorption', fontsize=12)
            ax2.set_title('Cumulative Integration', fontsize=12)
            ax2.legend(loc='best', fontsize=7)
            ax2.grid(True, alpha=0.3)
            
            plt.tight_layout()
            img_base64 = fig_to_base64(fig)
            
            return jsonify({
                'success': True,
                'image': img_base64,
                'n_peaks': n_peaks,
                'baseline': float(baseline),
                'total_area': float(total_area),
                'r2': float(r2),
                'peaks': peaks_info
            })
            
        except Exception as e:
            return jsonify({'error': f'拟合失败: {str(e)}'}), 400
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ==================== 原有路由 ====================

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload_files():
    """上传QMS和温度数据文件"""
    try:
        if 'qms_file' not in request.files or 'tem_file' not in request.files:
            return jsonify({'error': '请上传两个文件'}), 400
        
        qms_file = request.files['qms_file']
        tem_file = request.files['tem_file']
        
        if qms_file.filename == '' or tem_file.filename == '':
            return jsonify({'error': '请选择文件'}), 400
        
        with tempfile.NamedTemporaryFile(delete=False, suffix='.csv') as tmp_qms:
            qms_file.save(tmp_qms.name)
            qms_path = tmp_qms.name
        
        with tempfile.NamedTemporaryFile(delete=False, suffix='.tdms') as tmp_tem:
            tem_file.save(tmp_tem.name)
            tem_path = tmp_tem.name
        
        processor.load_data(qms_path, tem_path)
        
        temp_range = {
            'min': float(np.min(processor.qmsT)),
            'max': float(np.max(processor.qmsT))
        }
        
        mass_range = {
            'min': float(np.min(processor.mass_keys)),
            'max': float(np.max(processor.mass_keys))
        }
        
        available_masses = processor.mass_keys.tolist()
        
        temp_files['qms'] = qms_path
        temp_files['tem'] = tem_path
        
        return jsonify({
            'success': True,
            'temp_range': temp_range,
            'mass_range': mass_range,
            'available_masses': available_masses[:50],
            'n_masses': len(available_masses),
            'n_points': len(processor.qmsT),
            'qms_time_range': {
                'min': processor.qms.index.min().isoformat(),
                'max': processor.qms.index.max().isoformat()
            }
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/plot_heatmap', methods=['POST'])
def plot_heatmap():
    """绘制热力图"""
    try:
        data = request.json
        vmin = data.get('vmin', -15)
        vmax = data.get('vmax', -8)
        
        qms_data = processor.qms.iloc[:, :].copy()
        qms_data = qms_data.apply(pd.to_numeric, errors='coerce').fillna(0)
        
        min_val = 10 ** vmin
        qms_data = qms_data + min_val
        
        total_time = (qms_data.index[-1] - qms_data.index[0]).total_seconds() / 60
        
        fig, ax = plt.subplots(figsize=(12, 8))
        extent = (0, total_time, qms_data.columns[-1], qms_data.columns[0])
        
        log_data = np.log10(qms_data.T.values)
        log_data = np.nan_to_num(log_data, nan=vmin, posinf=vmax, neginf=vmin)
        
        im = ax.imshow(log_data, cmap="viridis", extent=extent,
                       vmin=vmin, vmax=vmax, interpolation='nearest', aspect='auto')
        
        ax.set_xlabel('Time (minute)', fontsize=12)
        ax.set_ylabel('Mass (amu)', fontsize=12)
        ax.set_title('QMS Heatmap', fontsize=14)
        
        mass_start = qms_data.columns[0]
        mass_end = qms_data.columns[-1]
        mass_step = max(10, int((mass_end - mass_start) / 10))
        yticks = np.arange(mass_start, mass_end, mass_step)
        ax.set_yticks(yticks)
        
        time_step = max(5, int(total_time / 10))
        xticks = np.arange(0, total_time, time_step)
        ax.set_xticks(xticks)
        
        cbar = fig.colorbar(im, ax=ax)
        cbar.set_label('log10(Intensity)', fontsize=10)
        
        img_base64 = fig_to_base64(fig)
        return jsonify({'success': True, 'image': img_base64})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/plot_tpd_curves', methods=['POST'])
def plot_tpd_curves():
    """绘制TPD曲线"""
    try:
        data = request.json
        masses = data.get('masses', [28, 29, 30, 31, 32])
        y_log = data.get('y_log', True)
        smooth = data.get('smooth', False)
        
        fig, ax = plt.subplots(figsize=(12, 8))
        
        for mass in masses:
            signal = processor.get_signal_for_mass(mass, smooth=smooth)
            if np.all(signal == 0):
                continue
            ax.plot(processor.qmsT, signal, '-', linewidth=1.5, 
                   label=f'{mass} amu', alpha=0.7)
        
        ax.set_xlabel('Temperature (K)', fontsize=12)
        ax.set_ylabel('Intensity', fontsize=12)
        
        if y_log:
            ax.set_yscale('log')
            all_signals = []
            for mass in masses:
                s = processor.get_signal_for_mass(mass)
                if np.any(s > 0):
                    all_signals.extend(s[s > 0])
            if all_signals:
                y_min = max(1e-15, np.min(all_signals) * 0.1)
                ax.set_ylim(bottom=y_min)
            title = 'TPD Curves (Log Scale)'
        else:
            title = 'TPD Curves (Linear Scale)'
        
        ax.set_title(title, fontsize=14)
        ax.set_xlabel('Temperature (K)', fontsize=12)
        ax.set_ylabel('Intensity (a.u.)', fontsize=12)
        ax.grid(True, alpha=0.3)
        
        if len(masses) <= 15:
            ax.legend(loc='best', fontsize=9)
        else:
            ax.legend(loc='center left', bbox_to_anchor=(1, 0.5), fontsize=8)
        
        plt.tight_layout()
        img_base64 = fig_to_base64(fig)
        return jsonify({'success': True, 'image': img_base64})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/plot_integral', methods=['POST'])
def plot_integral():
    """绘制累积积分曲线"""
    try:
        data = request.json
        masses = data.get('masses', [28, 29, 30, 31, 32])
        smooth = data.get('smooth', False)
        
        fig, ax = plt.subplots(figsize=(12, 8))
        
        for mass in masses:
            signal = processor.get_signal_for_mass(mass, smooth=smooth)
            if np.all(signal == 0):
                continue
            
            T = processor.qmsT.copy()
            y = signal.copy()
            
            sort_idx = np.argsort(T)
            T = T[sort_idx]
            y = y[sort_idx]
            
            mask = np.isfinite(T) & np.isfinite(y)
            T = T[mask]
            y = y[mask]
            
            if len(T) < 2:
                continue
            
            cum_y = cumulative_trapezoid(y, T, initial=0)
            ax.plot(T, cum_y, '-', linewidth=1.5, 
                   label=f'{mass} amu', alpha=0.7)
        
        ax.set_xlabel('Temperature (K)', fontsize=12)
        ax.set_ylabel('Cumulative Desorption (a.u.)', fontsize=12)
        ax.set_title('Cumulative Integral Curves', fontsize=14)
        ax.grid(True, alpha=0.3)
        
        if len(masses) <= 15:
            ax.legend(loc='best', fontsize=9)
        else:
            ax.legend(loc='center left', bbox_to_anchor=(1, 0.5), fontsize=8)
        
        plt.tight_layout()
        img_base64 = fig_to_base64(fig)
        return jsonify({'success': True, 'image': img_base64})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/check_linearity', methods=['POST'])
def check_linearity():
    """检查升温线性度 - 只使用QMS时间范围内的温度数据"""
    try:
        t_start = processor.qms.index.min()
        t_end = processor.qms.index.max()
        
        mask = (processor.tem.index >= t_start) & (processor.tem.index <= t_end)
        tem_cut = processor.tem.loc[mask]
        
        if len(tem_cut) == 0:
            return jsonify({'error': '温度数据与QMS数据时间范围无重叠'}), 400
        
        t = tem_cut.index
        T = tem_cut['sample'].astype(float).values
        t_sec = (t - t[0]).total_seconds()
        
        coef = np.polyfit(t_sec, T, 1)
        T_fit = np.polyval(coef, t_sec)
        
        ss_res = np.sum((T - T_fit)**2)
        ss_tot = np.sum((T - np.mean(T))**2)
        R2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0
        rms = np.sqrt(np.mean((T - T_fit)**2))
        
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
        
        ax1.scatter(t, T, s=5, label='Raw Temperature', alpha=0.7)
        ax1.plot(t, T_fit, 'r-', linewidth=2, label=f'Linear Fit (R²={R2:.5f})')
        ax1.set_xlabel('Time', fontsize=12)
        ax1.set_ylabel('Temperature (K)', fontsize=12)
        ax1.set_title('Temperature vs Time (QMS time range)', fontsize=14)
        ax1.legend()
        ax1.grid(True, alpha=0.3)
        ax1.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
        plt.setp(ax1.xaxis.get_majorticklabels(), rotation=45)
        
        residual = T - T_fit
        ax2.plot(t, residual, 'b-', alpha=0.7)
        ax2.axhline(y=0, color='r', linestyle='--', alpha=0.5)
        ax2.set_xlabel('Time', fontsize=12)
        ax2.set_ylabel('Residual (K)', fontsize=12)
        ax2.set_title(f'Residual (RMS = {rms:.3f} K)', fontsize=14)
        ax2.grid(True, alpha=0.3)
        ax2.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
        plt.setp(ax2.xaxis.get_majorticklabels(), rotation=45)
        
        plt.tight_layout()
        img_base64 = fig_to_base64(fig)
        
        return jsonify({
            'success': True,
            'image': img_base64,
            'slope': coef[0],
            'slope_per_min': coef[0] * 60,
            'intercept': coef[1],
            'r2': R2,
            'rms': rms,
            'n_points': len(t)
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/analyze_peak', methods=['POST'])
def analyze_peak():
    """分析单个峰 - 简化版"""
    try:
        data = request.json
        mass = data.get('mass', 28)
        T_start = data.get('T_start', 100)
        T_end = data.get('T_end', 300)
        baseline_window = data.get('baseline_window', 20)
        baseline_mode = data.get('baseline_mode', 'both')
        
        signal = processor.get_signal_for_mass(mass)
        T = processor.qmsT
        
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
            mask_peak_temp = (T >= T_start) & (T <= T_end)
            if np.sum(mask_peak_temp) > 0:
                baseline = np.min(signal[mask_peak_temp])
            else:
                baseline = np.min(signal)
        
        mask_peak = (T >= T_start) & (T <= T_end)
        signal_corrected = signal - baseline
        signal_corrected[signal_corrected < 0] = 0
        
        if np.sum(mask_peak) >= 2:
            area = np.trapz(signal_corrected[mask_peak], T[mask_peak])
        else:
            area = 0
        
        fig, ax = plt.subplots(figsize=(10, 6))
        
        ax.plot(T, signal, 'b-', linewidth=1.5, label=f'Mass {mass}')
        ax.axvspan(T_start, T_end, alpha=0.3, color='green', label='Peak region')
        
        if baseline_mode in ['both', 'left']:
            ax.axvspan(T_start - baseline_window, T_start, alpha=0.2, color='orange', label='Baseline region')
        if baseline_mode in ['both', 'right']:
            ax.axvspan(T_end, T_end + baseline_window, alpha=0.2, color='orange')
        
        ax.axhline(y=baseline, color='red', linestyle='--', label=f'Baseline = {baseline:.2e}')
        
        ax.set_xlabel('Temperature (K)', fontsize=12)
        ax.set_ylabel('Intensity', fontsize=12)
        ax.set_title(f'TPD Analysis - Mass {mass}', fontsize=14)
        ax.grid(True, alpha=0.3)
        ax.legend(loc='best')
        
        text_str = f'Peak Area = {area:.4e}\nBaseline = {baseline:.4e}\nBaseline mode: {baseline_mode}'
        ax.text(0.02, 0.95, text_str, transform=ax.transAxes, fontsize=10,
                verticalalignment='top', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.5))
        
        plt.tight_layout()
        img_base64 = fig_to_base64(fig)
        
        return jsonify({
            'success': True,
            'image': img_base64,
            'area': area,
            'baseline': baseline
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/save_peak_params', methods=['POST'])
def save_peak_params():
    """保存当前峰的参数到已保存列表"""
    try:
        data = request.json
        mass = data.get('mass', 28)
        T_start = data.get('T_start', 100)
        T_end = data.get('T_end', 300)
        baseline_window = data.get('baseline_window', 20)
        baseline_mode = data.get('baseline_mode', 'both')
        
        signal = processor.get_signal_for_mass(mass)
        T = processor.qmsT
        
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
            mask_peak_temp = (T >= T_start) & (T <= T_end)
            if np.sum(mask_peak_temp) > 0:
                baseline = np.min(signal[mask_peak_temp])
            else:
                baseline = np.min(signal)
        
        mask_peak = (T >= T_start) & (T <= T_end)
        signal_corrected = signal - baseline
        signal_corrected[signal_corrected < 0] = 0
        
        if np.sum(mask_peak) >= 2:
            area = np.trapz(signal_corrected[mask_peak], T[mask_peak])
        else:
            area = 0
        
        processor.saved_params[mass] = {
            'mass': mass,
            'T_start': T_start,
            'T_end': T_end,
            'baseline_window': baseline_window,
            'baseline_mode': baseline_mode,
            'area': float(area),
            'baseline': float(baseline),
            'method': 'standard'
        }
        
        return jsonify({
            'success': True,
            'saved_masses': list(processor.saved_params.keys()),
            'total_saved': len(processor.saved_params)
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/get_saved_params', methods=['GET'])
def get_saved_params():
    """获取所有已保存的参数"""
    return jsonify({
        'success': True,
        'saved_params': processor.saved_params,
        'saved_masses': list(processor.saved_params.keys())
    })

@app.route('/delete_saved_param', methods=['POST'])
def delete_saved_param():
    """删除已保存的参数"""
    try:
        data = request.json
        mass = data.get('mass')
        if mass in processor.saved_params:
            del processor.saved_params[mass]
        return jsonify({
            'success': True,
            'saved_masses': list(processor.saved_params.keys())
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/batch_analyze_saved', methods=['POST'])
def batch_analyze_saved():
    """批量分析已保存的质量通道"""
    try:
        if len(processor.saved_params) == 0:
            return jsonify({'error': '没有已保存的参数，请先在"单峰分析"中保存数据'}), 400
        
        results = list(processor.saved_params.values())
        
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
        
        # 生成标签
        labels = []
        areas = []
        for r in results:
            if r.get('method') == 'gaussian':
                labels.append(f"Gauss {r['mass']} amu")
            else:
                labels.append(f"{r['mass']} amu")
            areas.append(r['area'])
        
        colors = plt.cm.viridis(np.linspace(0, 1, len(labels)))
        
        ax1.bar(range(len(labels)), areas, color=colors, alpha=0.7)
        ax1.set_xticks(range(len(labels)))
        ax1.set_xticklabels(labels, rotation=45)
        ax1.set_xlabel('Mass (amu)', fontsize=12)
        ax1.set_ylabel('Peak Area', fontsize=12)
        ax1.set_title('Peak Areas (Linear Scale)', fontsize=14)
        ax1.grid(True, alpha=0.3, axis='y')
        
        ax2.bar(range(len(labels)), areas, color=colors, alpha=0.7)
        ax2.set_yscale('log')
        ax2.set_xticks(range(len(labels)))
        ax2.set_xticklabels(labels, rotation=45)
        ax2.set_xlabel('Mass (amu)', fontsize=12)
        ax2.set_ylabel('Peak Area (log scale)', fontsize=12)
        ax2.set_title('Peak Areas (Log Scale)', fontsize=14)
        ax2.grid(True, alpha=0.3, axis='y')
        
        plt.tight_layout()
        img_base64 = fig_to_base64(fig)
        
        clean_results = []
        for r in results:
            clean_results.append({
                'mass': r.get('mass', 0),
                'area': float(r.get('area', 0)),
                'baseline': float(r.get('baseline', 0)),
                'T_start': float(r.get('T_start', 0)),
                'T_end': float(r.get('T_end', 0)),
                'method': r.get('method', 'standard')
            })
        
        return jsonify({
            'success': True,
            'image': img_base64,
            'results': clean_results
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def fig_to_base64(fig):
    """将matplotlib图形转换为base64字符串"""
    buf = io.BytesIO()
    fig.savefig(buf, format='png', dpi=100, bbox_inches='tight')
    buf.seek(0)
    img_base64 = base64.b64encode(buf.read()).decode('utf-8')
    plt.close(fig)
    return img_base64

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)