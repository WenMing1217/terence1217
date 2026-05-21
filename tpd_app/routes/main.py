"""Main analysis routes."""

from flask import Blueprint, render_template, request, jsonify
import tempfile
import traceback
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from scipy.integrate import cumulative_trapezoid
from scipy.signal import savgol_filter, find_peaks, peak_widths
from scipy.optimize import curve_fit

from ..processors import processor, multi_processor, temp_files
from ..plotting import fig_to_base64

bp = Blueprint('main', __name__)


@bp.route('/')
def index():
    return render_template('index.html')

@bp.route('/upload', methods=['POST'])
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

@bp.route('/plot_heatmap', methods=['POST'])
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

@bp.route('/plot_tpd_curves', methods=['POST'])
def plot_tpd_curves():
    """绘制TPD曲线"""
    try:
        data = request.json
        masses = data.get('masses', [28, 29, 30, 31, 32])
        y_log = data.get('y_log', True)
        smooth = data.get('smooth', False)
        range_mode = data.get('range_mode', 'default')
        manual_range = None
        if range_mode == 'manual':
            try:
                x_min = float(data.get('x_min'))
                x_max = float(data.get('x_max'))
                y_min = float(data.get('y_min'))
                y_max = float(data.get('y_max'))
            except (TypeError, ValueError):
                return jsonify({'error': '手动截取模式下请完整输入 X起始、X终止、Y起始、Y终止 四个数值'}), 400
            if not all(np.isfinite(v) for v in [x_min, x_max, y_min, y_max]):
                return jsonify({'error': '手动截取范围必须为有效数值'}), 400
            if x_min >= x_max or y_min >= y_max:
                return jsonify({'error': '手动截取范围需满足：X起始 < X终止，Y起始 < Y终止'}), 400
            if y_log and y_min <= 0:
                return jsonify({'error': '对数坐标下 Y起始 必须大于 0'}), 400
            manual_range = (x_min, x_max, y_min, y_max)
        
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
        if manual_range is not None:
            x_min, x_max, y_min, y_max = manual_range
            ax.set_xlim(x_min, x_max)
            ax.set_ylim(y_min, y_max)
        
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

@bp.route('/plot_integral', methods=['POST'])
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

@bp.route('/check_linearity', methods=['POST'])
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

@bp.route('/analyze_peak', methods=['POST'])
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

@bp.route('/save_peak_params', methods=['POST'])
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

@bp.route('/get_saved_params', methods=['GET'])
def get_saved_params():
    """获取所有已保存的参数"""
    return jsonify({
        'success': True,
        'saved_params': processor.saved_params,
        'saved_masses': list(processor.saved_params.keys())
    })

@bp.route('/delete_saved_param', methods=['POST'])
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

@bp.route('/batch_analyze_saved', methods=['POST'])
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
