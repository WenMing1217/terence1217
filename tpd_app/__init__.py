"""Application factory for the TPD/QMS analysis web app."""

import warnings
from flask import Flask
from flask_cors import CORS
import matplotlib.pyplot as plt


def create_app():
    warnings.filterwarnings('ignore')

    app = Flask(
        __name__,
        template_folder='../templates',
        static_folder='../static',
    )
    CORS(app)
    app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024

    # 设置matplotlib中文字体
    plt.rcParams['font.sans-serif'] = ['SimHei', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False

    from .routes.main import bp as main_bp
    from .routes.gaussian import bp as gaussian_bp
    from .routes.multitemp import bp as multitemp_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(gaussian_bp)
    app.register_blueprint(multitemp_bp)

    return app
