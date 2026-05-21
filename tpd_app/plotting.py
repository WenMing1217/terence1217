"""Plotting helpers."""

import io
import base64
import math
import matplotlib.pyplot as plt
import matplotlib.text as mtext


def _get_requested_plot_font_size():
    """从当前 Flask 请求中读取前端传来的统一图像字号。"""
    try:
        from flask import request
        data = request.get_json(silent=True) or {}
        raw_size = data.get('plot_font_size')
    except Exception:
        raw_size = None

    if raw_size in (None, ''):
        return None

    try:
        font_size = float(raw_size)
    except (TypeError, ValueError):
        return None

    if not math.isfinite(font_size):
        return None

    # 避免误输入导致图片不可读；前端也会做同样范围限制。
    return max(4.0, min(72.0, font_size))


def _apply_uniform_font_size(fig, font_size):
    """把图中所有文字统一为指定字号，包括标题、坐标轴、刻度、图例和注释。"""
    if font_size is None:
        return

    for text_obj in fig.findobj(match=mtext.Text):
        text_obj.set_fontsize(font_size)

    for ax in fig.axes:
        try:
            ax.tick_params(axis='both', which='both', labelsize=font_size)
        except Exception:
            pass

        legend = ax.get_legend()
        if legend is not None:
            for text_obj in legend.findobj(match=mtext.Text):
                text_obj.set_fontsize(font_size)


def fig_to_base64(fig):
    """将matplotlib图形转换为base64字符串，并按前端设置统一文字字号。"""
    _apply_uniform_font_size(fig, _get_requested_plot_font_size())
    try:
        fig.tight_layout()
    except Exception:
        pass
    buf = io.BytesIO()
    fig.savefig(buf, format='png', dpi=100, bbox_inches='tight')
    buf.seek(0)
    img_base64 = base64.b64encode(buf.read()).decode('utf-8')
    plt.close(fig)
    return img_base64
