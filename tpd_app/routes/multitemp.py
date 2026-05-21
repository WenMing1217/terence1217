"""Multi-temperature comparison routes."""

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

bp = Blueprint('multitemp', __name__)


@bp.route('/add_multitemp_dataset', methods=['POST'])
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

@bp.route('/get_multitemp_datasets', methods=['GET'])
def get_multitemp_datasets():
    """获取所有已添加的数据集"""
    return jsonify({
        'success': True,
        'datasets': list(multi_processor.datasets.keys()),
        'saved_peaks': multi_processor.saved_peaks
    })

@bp.route('/preview_multitemp_peak', methods=['POST'])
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

@bp.route('/save_multitemp_peak', methods=['POST'])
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

@bp.route('/preview_multitemp_gaussian', methods=['POST'])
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

@bp.route('/save_multitemp_gaussian', methods=['POST'])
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

@bp.route('/delete_multitemp_peak', methods=['POST'])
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

@bp.route('/clear_multitemp_all', methods=['POST'])
def clear_multitemp_all():
    """清空所有多温度数据"""
    try:
        multi_processor.datasets = {}
        multi_processor.saved_peaks = {}
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@bp.route('/compare_multitemp_results', methods=['POST'])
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
