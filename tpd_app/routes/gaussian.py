"""Gaussian fitting routes."""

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

bp = Blueprint('gaussian', __name__)


@bp.route('/gaussian_fit_preview', methods=['POST'])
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

@bp.route('/save_gaussian_peak', methods=['POST'])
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

@bp.route('/auto_detect_peaks', methods=['POST'])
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


@bp.route('/gaussian_fit_manual', methods=['POST'])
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
