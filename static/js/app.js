let qmsFile = null;
        let temFile = null;
        let dataLoaded = false;
        let availableMasses = [];
        
        // 存储当前高斯拟合结果
        let currentGaussFitResults = null;
        let currentManualFitResults = null;
        let currentMultitempGaussResults = null;
        
        // 手动模式峰参数存储
        let currentPeaks = [];
        
        // ==================== 全局图片字号设置 ====================
        const DEFAULT_PLOT_FONT_SIZE = 12;
        
        function getGlobalPlotFontSize() {
            const input = document.getElementById('globalPlotFontSize');
            const rawValue = input ? input.value : localStorage.getItem('globalPlotFontSize');
            const parsed = parseFloat(rawValue);
            if (!Number.isFinite(parsed)) return DEFAULT_PLOT_FONT_SIZE;
            return Math.min(72, Math.max(4, parsed));
        }
        
        function saveGlobalPlotFontSize() {
            const input = document.getElementById('globalPlotFontSize');
            if (!input) return;
            const value = getGlobalPlotFontSize();
            input.value = value;
            localStorage.setItem('globalPlotFontSize', value);
        }
        
        function addPlotFontSizeToPayload(payload = {}) {
            return { ...payload, plot_font_size: getGlobalPlotFontSize() };
        }
        
        // 自动给所有后端 POST 请求附加字号参数；这样线性度、热力图、高斯、多温对比等所有图片都会统一生效。
        (function patchFetchWithPlotFontSize() {
            const originalFetch = window.fetch.bind(window);
            window.fetch = (input, init = {}) => {
                try {
                    const url = typeof input === 'string' ? input : (input && input.url) ? input.url : '';
                    const method = (init.method || (input && input.method) || 'GET').toUpperCase();
                    const isSameOrigin = !/^https?:\/\//i.test(url) || url.startsWith(window.location.origin);
                    const shouldSkip = url.includes('/upload');
                    if (isSameOrigin && method === 'POST' && !shouldSkip) {
                        const nextInit = { ...init };
                        const headers = new Headers(nextInit.headers || {});
                        const contentType = headers.get('Content-Type') || headers.get('content-type') || '';
                        if (!nextInit.body) {
                            headers.set('Content-Type', 'application/json');
                            nextInit.body = JSON.stringify(addPlotFontSizeToPayload({}));
                        } else if (contentType.includes('application/json') && typeof nextInit.body === 'string') {
                            const payload = JSON.parse(nextInit.body || '{}');
                            nextInit.body = JSON.stringify(addPlotFontSizeToPayload(payload));
                        }
                        nextInit.headers = Object.fromEntries(headers.entries());
                        return originalFetch(input, nextInit);
                    }
                } catch (error) {
                    console.warn('附加图片字号参数失败，将使用原始请求:', error);
                }
                return originalFetch(input, init);
            };
        })();
        
        const qmsUploadBox = document.getElementById('qmsUploadBox');
        const temUploadBox = document.getElementById('temUploadBox');
        const qmsFileInput = document.getElementById('qmsFileInput');
        const temFileInput = document.getElementById('temFileInput');
        const qmsFileName = document.getElementById('qmsFileName');
        const temFileName = document.getElementById('temFileName');
        const uploadBtn = document.getElementById('uploadBtn');
        
        const globalPlotFontSizeInput = document.getElementById('globalPlotFontSize');
        const savedPlotFontSize = localStorage.getItem('globalPlotFontSize');
        if (globalPlotFontSizeInput && savedPlotFontSize) globalPlotFontSizeInput.value = savedPlotFontSize;
        if (globalPlotFontSizeInput) globalPlotFontSizeInput.addEventListener('change', saveGlobalPlotFontSize);
        const resetPlotFontSizeBtn = document.getElementById('resetPlotFontSizeBtn');
        if (resetPlotFontSizeBtn) {
            resetPlotFontSizeBtn.addEventListener('click', () => {
                if (globalPlotFontSizeInput) globalPlotFontSizeInput.value = DEFAULT_PLOT_FONT_SIZE;
                saveGlobalPlotFontSize();
                showMessage('图片字号已恢复为 12 pt', 'success');
            });
        }
        
        const curveRangeMode = document.getElementById('curveRangeMode');
        const curveManualRangeControls = document.getElementById('curveManualRangeControls');
        if (curveRangeMode && curveManualRangeControls) {
            curveRangeMode.addEventListener('change', () => {
                curveManualRangeControls.style.display = curveRangeMode.value === 'manual' ? 'flex' : 'none';
            });
        }
        
        function showMessage(message, type = 'success') {
            const msgDiv = document.createElement('div');
            msgDiv.className = `message ${type}`;
            msgDiv.textContent = message;
            document.body.appendChild(msgDiv);
            setTimeout(() => msgDiv.remove(), 3000);
        }
        
        function setupUploadBox(box, input, fileNameSpan) {
            box.addEventListener('click', () => input.click());
            input.addEventListener('change', (e) => {
                const file = e.target.files[0];
                if (file) {
                    fileNameSpan.textContent = file.name;
                    if (box.id === 'qmsUploadBox') qmsFile = file;
                    else temFile = file;
                    checkUploadReady();
                }
            });
            box.addEventListener('dragover', (e) => { e.preventDefault(); box.classList.add('dragover'); });
            box.addEventListener('dragleave', () => { box.classList.remove('dragover'); });
            box.addEventListener('drop', (e) => {
                e.preventDefault();
                box.classList.remove('dragover');
                const file = e.dataTransfer.files[0];
                if (file) {
                    if (box.id === 'qmsUploadBox' && !file.name.endsWith('.csv')) { showMessage('请上传CSV文件', 'error'); return; }
                    if (box.id === 'temUploadBox' && !file.name.endsWith('.tdms')) { showMessage('请上传TDMS文件', 'error'); return; }
                    fileNameSpan.textContent = file.name;
                    if (box.id === 'qmsUploadBox') qmsFile = file;
                    else temFile = file;
                    checkUploadReady();
                }
            });
        }
        
        function checkUploadReady() { uploadBtn.disabled = !(qmsFile && temFile); }
        
        setupUploadBox(qmsUploadBox, qmsFileInput, qmsFileName);
        setupUploadBox(temUploadBox, temFileInput, temFileName);
        
        document.querySelectorAll('.mode-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                document.querySelectorAll('.mode-btn').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                const badge = document.getElementById('currentModeBadge');
                const modeLabel = btn.dataset.label || btn.dataset.mode || 'QMS';
                if (badge) badge.textContent = `${modeLabel} 模式 · 通用读取`;
            });
        });
        
        uploadBtn.addEventListener('click', async () => {
            const formData = new FormData();
            formData.append('qms_file', qmsFile);
            formData.append('tem_file', temFile);
            uploadBtn.disabled = true;
            uploadBtn.textContent = '⏳ 上传中...';
            try {
                const response = await fetch('/upload', { method: 'POST', body: formData });
                const data = await response.json();
                if (data.success) {
                    dataLoaded = true;
                    availableMasses = data.available_masses;
                    showMessage('数据加载成功！');
                    document.getElementById('dataInfo').innerHTML = `
                        <strong>📊 数据概览</strong><br>
                        🌡️ 温度范围: ${data.temp_range.min.toFixed(1)} - ${data.temp_range.max.toFixed(1)} K<br>
                        ⚖️ 质量范围: ${data.mass_range.min.toFixed(1)} - ${data.mass_range.max.toFixed(1)} amu<br>
                        📈 质量通道数: ${data.n_masses}<br>
                        📍 数据点数: ${data.n_points}<br>
                        💡 提示: 线性度检验将使用QMS时间范围内的温度数据
                    `;
                    updateMassTags();
                    refreshSavedList();
                } else { showMessage(data.error, 'error'); }
            } catch (error) { showMessage('上传失败: ' + error.message, 'error'); }
            finally { uploadBtn.disabled = false; uploadBtn.textContent = '🚀 开始分析'; }
        });
        
        function updateMassTags() {
            const commonMasses = [18, 27, 28, 29, 30, 31, 32, 33, 34, 44, 50, 55, 56, 60, 61, 62];
            const container = document.getElementById('massTags');
            if (container) {
                container.innerHTML = commonMasses.map(m => `<span class="mass-tag" data-mass="${m}">${m} amu</span>`).join('');
                document.querySelectorAll('.mass-tag').forEach(tag => {
                    tag.addEventListener('click', () => {
                        const mass = tag.dataset.mass;
                        const massInput = document.getElementById('curveMasses');
                        let masses = massInput.value.split(',').map(m => parseInt(m.trim()));
                        if (masses.includes(parseInt(mass))) { masses = masses.filter(m => m !== parseInt(mass)); }
                        else { masses.push(parseInt(mass)); }
                        masses.sort((a,b) => a-b);
                        massInput.value = masses.join(',');
                    });
                });
            }
        }
        
        async function refreshSavedList() {
            try {
                const response = await fetch('/get_saved_params');
                const data = await response.json();
                const container = document.getElementById('savedParamsList');
                if (data.saved_masses && Object.keys(data.saved_masses).length > 0) {
                    let html = '';
                    for (const [key, val] of Object.entries(data.saved_masses)) {
                        const methodTag = val.method === 'gaussian' ? '📈高斯' : '📊';
                        html += `<div class="saved-item">${methodTag} ${val.mass} amu (${val.T_start}-${val.T_end}K)<span class="remove" onclick="deleteSavedParam('${key}')">✕</span></div>`;
                    }
                    container.innerHTML = html;
                    container.innerHTML += '<div style="margin-top: 10px;">共 ' + Object.keys(data.saved_masses).length + ' 个已保存</div>';
                } else { container.innerHTML = '<div class="info-note">暂无保存的数据</div>'; }
            } catch (error) { console.error('刷新失败:', error); }
        }
        
        window.deleteSavedParam = async function(key) {
            try {
                await fetch('/delete_saved_param', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mass: key }) });
                showMessage(`已删除数据`, 'success');
                refreshSavedList();
            } catch (error) { showMessage('删除失败: ' + error.message, 'error'); }
        };
        
        // 线性度检验
        document.getElementById('checkLinearityBtn').addEventListener('click', async () => {
            if (!dataLoaded) { showMessage('请先上传数据文件', 'error'); return; }
            const container = document.getElementById('linearityContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>检验中...</div>';
            try {
                const response = await fetch('/check_linearity', { method: 'POST' });
                const data = await response.json();
                if (data.success) {
                    container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="Linearity Check">`;
                    let qualityText = data.r2 > 0.999 ? '✅ 线性度优秀' : (data.r2 > 0.99 ? '⚠️ 线性度可接受' : '❌ 线性度较差');
                    document.getElementById('linearityStats').innerHTML = `升温速率: ${data.slope.toFixed(4)} K/s (${data.slope_per_min.toFixed(2)} K/min) | R²: ${data.r2.toFixed(6)} | ${qualityText}`;
                } else { container.innerHTML = `<div class="loading">错误: ${data.error}</div>`; }
            } catch (error) { container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`; }
        });
        
        document.getElementById('plotHeatmapBtn').addEventListener('click', async () => {
            if (!dataLoaded) { showMessage('请先上传数据文件', 'error'); return; }
            const container = document.getElementById('heatmapContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>生成热力图中...</div>';
            try {
                const response = await fetch('/plot_heatmap', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ vmin: parseFloat(document.getElementById('heatmapVmin').value), vmax: parseFloat(document.getElementById('heatmapVmax').value) })
                });
                const data = await response.json();
                if (data.success) { container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="Heatmap">`; }
                else { container.innerHTML = `<div class="loading">错误: ${data.error}</div>`; }
            } catch (error) { container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`; }
        });
        
        document.getElementById('plotCurvesBtn').addEventListener('click', async () => {
            if (!dataLoaded) { showMessage('请先上传数据文件', 'error'); return; }
            const container = document.getElementById('curvesContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>绘制曲线中...</div>';
            try {
                const masses = document.getElementById('curveMasses').value.split(',').map(m => parseFloat(m.trim()));
                const response = await fetch('/plot_tpd_curves', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        masses: masses,
                        y_log: document.getElementById('curveLogY').checked,
                        smooth: document.getElementById('curveSmooth').checked,
                        range_mode: document.getElementById('curveRangeMode').value,
                        x_min: parseFloat(document.getElementById('curveXMin').value),
                        x_max: parseFloat(document.getElementById('curveXMax').value),
                        y_min: parseFloat(document.getElementById('curveYMin').value),
                        y_max: parseFloat(document.getElementById('curveYMax').value)
                    })
                });
                const data = await response.json();
                if (data.success) { container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="TPD Curves">`; }
                else { container.innerHTML = `<div class="loading">错误: ${data.error}</div>`; }
            } catch (error) { container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`; }
        });
        
        document.getElementById('plotIntegralBtn').addEventListener('click', async () => {
            if (!dataLoaded) { showMessage('请先上传数据文件', 'error'); return; }
            const container = document.getElementById('integralContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>计算积分曲线中...</div>';
            try {
                const masses = document.getElementById('integralMasses').value.split(',').map(m => parseFloat(m.trim()));
                const response = await fetch('/plot_integral', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ masses: masses, smooth: document.getElementById('integralSmooth').checked })
                });
                const data = await response.json();
                if (data.success) { container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="Integral Curves">`; }
                else { container.innerHTML = `<div class="loading">错误: ${data.error}</div>`; }
            } catch (error) { container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`; }
        });
        
        document.getElementById('analyzePeakBtn').addEventListener('click', async () => {
            if (!dataLoaded) { showMessage('请先上传数据文件', 'error'); return; }
            const container = document.getElementById('peakPlotContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>分析中...</div>';
            try {
                const response = await fetch('/analyze_peak', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        mass: parseFloat(document.getElementById('peakMass').value),
                        T_start: parseFloat(document.getElementById('peakTStart').value),
                        T_end: parseFloat(document.getElementById('peakTEnd').value),
                        baseline_window: parseFloat(document.getElementById('peakBaselineWindow').value),
                        baseline_mode: document.getElementById('peakBaselineMode').value
                    })
                });
                const data = await response.json();
                if (data.success) { container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="Peak Analysis">`; }
                else { container.innerHTML = `<div class="loading">错误: ${data.error}</div>`; }
            } catch (error) { container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`; }
        });
        
        document.getElementById('savePeakBtn').addEventListener('click', async () => {
            if (!dataLoaded) { showMessage('请先上传数据文件', 'error'); return; }
            try {
                const response = await fetch('/save_peak_params', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        mass: parseFloat(document.getElementById('peakMass').value),
                        T_start: parseFloat(document.getElementById('peakTStart').value),
                        T_end: parseFloat(document.getElementById('peakTEnd').value),
                        baseline_window: parseFloat(document.getElementById('peakBaselineWindow').value),
                        baseline_mode: document.getElementById('peakBaselineMode').value
                    })
                });
                const data = await response.json();
                if (data.success) { showMessage(`已保存 ${document.getElementById('peakMass').value} amu 的数据`, 'success'); refreshSavedList(); }
                else { showMessage(data.error, 'error'); }
            } catch (error) { showMessage('保存失败: ' + error.message, 'error'); }
        });
        
        // ==================== 手动高斯拟合功能 ====================
        
        // 模式切换
        document.getElementById('gaussFitMode').addEventListener('change', function() {
            const mode = this.value;
            if (mode === 'auto') {
                document.getElementById('autoFitPanel').style.display = 'block';
                document.getElementById('manualFitPanel').style.display = 'none';
            } else {
                document.getElementById('autoFitPanel').style.display = 'none';
                document.getElementById('manualFitPanel').style.display = 'block';
            }
        });
        
        // 添加峰
        document.getElementById('addPeakBtn').addEventListener('click', () => {
            // 获取当前温度区间的中点作为默认中心
            const T_start = parseFloat(document.getElementById('gaussTStart').value);
            const T_end = parseFloat(document.getElementById('gaussTEnd').value);
            const defaultCenter = (T_start + T_end) / 2;
            currentPeaks.push({
                center: defaultCenter,
                height: 1e-10,
                sigma: 10
            });
            renderPeaksTable();
        });
        
        // 清空所有峰
        document.getElementById('clearPeaksBtn').addEventListener('click', () => {
            currentPeaks = [];
            renderPeaksTable();
        });
        
        // 删除单个峰
        window.deletePeak = function(index) {
            currentPeaks.splice(index, 1);
            renderPeaksTable();
        };
        
        // 更新峰参数（中心、sigma）
        window.updatePeakParam = function(index, param, value) {
            const numValue = parseFloat(value);
            if (!isNaN(numValue)) {
                if (param === 'center') currentPeaks[index].center = numValue;
                else if (param === 'sigma') currentPeaks[index].sigma = numValue;
                renderPeaksTable();
            }
        };
        
        // 更新峰高（支持科学计数法）
        window.updatePeakHeight = function(index, value) {
            let numericValue;
            if (typeof value === 'string' && (value.toLowerCase().includes('e'))) {
                numericValue = parseFloat(value);
            } else {
                numericValue = parseFloat(value);
            }
            if (!isNaN(numericValue)) {
                currentPeaks[index].height = numericValue;
                renderPeaksTable();
            }
        };
        
        // 渲染峰参数表格
        function renderPeaksTable() {
            const tbody = document.getElementById('peaksTableBody');
            if (currentPeaks.length === 0) {
                tbody.innerHTML = '<tr><td colspan="5" style="text-align: center;">暂无峰，点击"添加峰"或"自动检测峰"</td></tr>';
                return;
            }
            
            tbody.innerHTML = currentPeaks.map((peak, idx) => {
                // 科学计数法显示峰高
                let heightDisplay = '';
                if (Math.abs(peak.height) < 0.001 || Math.abs(peak.height) > 1000) {
                    heightDisplay = peak.height.toExponential(4);
                } else {
                    heightDisplay = peak.height.toFixed(6);
                }
                
                return `
                    <tr>
                        <td>${idx + 1}</td>
                        <td>
                            <input type="number" value="${peak.center.toFixed(1)}" step="5" 
                                   style="width: 100px;" onchange="updatePeakParam(${idx}, 'center', this.value)">
                        </td>
                        <td>
                            <input type="text" value="${heightDisplay}" 
                                   class="scientific-input" style="width: 130px;" 
                                   onchange="updatePeakHeight(${idx}, this.value)">
                        </td>
                        <td>
                            <input type="number" value="${peak.sigma.toFixed(1)}" step="2" 
                                   style="width: 80px;" onchange="updatePeakParam(${idx}, 'sigma', this.value)">
                        </td>
                        <td>
                            <button class="danger" style="padding: 2px 8px;" onclick="deletePeak(${idx})">删除</button>
                        </td>
                    </tr>
                `;
            }).join('');
        }
        
        // 自动检测峰
        document.getElementById('autoDetectPeaksBtn').addEventListener('click', async () => {
            if (!dataLoaded) { showMessage('请先上传数据文件', 'error'); return; }
            
            const btn = document.getElementById('autoDetectPeaksBtn');
            btn.disabled = true;
            btn.textContent = '⏳ 检测中...';
            
            try {
                const response = await fetch('/auto_detect_peaks', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        mass: parseFloat(document.getElementById('gaussMass').value),
                        T_start: parseFloat(document.getElementById('gaussTStart').value),
                        T_end: parseFloat(document.getElementById('gaussTEnd').value),
                        baseline_window: parseFloat(document.getElementById('gaussBaselineWindow').value),
                        baseline_mode: document.getElementById('gaussBaselineMode').value
                    })
                });
                const data = await response.json();
                
                if (data.success && data.peaks.length > 0) {
                    currentPeaks = data.peaks.map(p => ({
                        center: p.center,
                        height: p.height,
                        sigma: p.width
                    }));
                    renderPeaksTable();
                    showMessage(`检测到 ${currentPeaks.length} 个峰`, 'success');
                } else if (data.success && data.peaks.length === 0) {
                    showMessage('未检测到明显的峰，请手动添加', 'error');
                } else {
                    showMessage(data.error, 'error');
                }
            } catch (error) {
                showMessage('检测失败: ' + error.message, 'error');
            } finally {
                btn.disabled = false;
                btn.textContent = '🔎 自动检测峰';
            }
        });
        
        // 自动拟合预览
        document.getElementById('previewGaussFitBtn').addEventListener('click', async () => {
            if (!dataLoaded) { showMessage('请先上传数据文件', 'error'); return; }
            const container = document.getElementById('gaussPlotContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>拟合中...</div>';
            try {
                const response = await fetch('/gaussian_fit_preview', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        mass: parseFloat(document.getElementById('gaussMass').value),
                        T_start: parseFloat(document.getElementById('gaussTStart').value),
                        T_end: parseFloat(document.getElementById('gaussTEnd').value),
                        n_peaks: parseInt(document.getElementById('gaussNPeaks').value),
                        baseline_window: parseFloat(document.getElementById('gaussBaselineWindow').value),
                        baseline_mode: document.getElementById('gaussBaselineMode').value
                    })
                });
                const data = await response.json();
                if (data.success) {
                    container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="Gaussian Fit">`;
                    currentGaussFitResults = data;
                    let peaksHtml = '<table class="results-table"><thead><tr><th>峰编号</th><th>峰中心 (K)</th><th>σ (K)</th><th>FWHM (K)</th><th>峰面积</th></tr></thead><tbody>';
                    for (const p of data.peaks) {
                        peaksHtml += `<tr><td>${p.peak_num}</td><td>${p.center.toFixed(2)}</td><td>${p.sigma.toFixed(2)}</td><td>${p.fwhm.toFixed(2)}</td><td>${p.area.toExponential(4)}</td></tr>`;
                    }
                    peaksHtml += `</tbody></table>`;
                    document.getElementById('gaussResultsDetail').innerHTML = `
                        <strong>📊 自动拟合结果</strong><br>
                        基线值: ${data.baseline.toExponential(4)}<br>
                        总峰面积: ${data.total_area.toExponential(4)}<br>
                        拟合优度 R²: ${data.r2.toFixed(6)}<br><br>
                        ${peaksHtml}
                    `;
                } else { container.innerHTML = `<div class="loading">错误: ${data.error}</div>`; }
            } catch (error) { container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`; }
        });
        
        // 保存自动拟合结果
        document.getElementById('saveGaussPeakBtn').addEventListener('click', async () => {
            if (!currentGaussFitResults) { showMessage('请先点击"预览拟合"进行拟合', 'error'); return; }
            try {
                const response = await fetch('/save_gaussian_peak', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        mass: parseFloat(document.getElementById('gaussMass').value),
                        T_start: parseFloat(document.getElementById('gaussTStart').value),
                        T_end: parseFloat(document.getElementById('gaussTEnd').value),
                        n_peaks: parseInt(document.getElementById('gaussNPeaks').value),
                        baseline_window: parseFloat(document.getElementById('gaussBaselineWindow').value),
                        baseline_mode: document.getElementById('gaussBaselineMode').value,
                        fit_results: currentGaussFitResults
                    })
                });
                const data = await response.json();
                if (data.success) { showMessage(`已保存高斯拟合结果`, 'success'); refreshSavedList(); }
                else { showMessage(data.error, 'error'); }
            } catch (error) { showMessage('保存失败: ' + error.message, 'error'); }
        });
        
        // 手动模式预览拟合
        document.getElementById('previewManualFitBtn').addEventListener('click', async () => {
            if (!dataLoaded) { showMessage('请先上传数据文件', 'error'); return; }
            if (currentPeaks.length === 0) { showMessage('请先添加峰参数', 'error'); return; }
            
            const container = document.getElementById('gaussPlotContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>拟合中...</div>';
            
            try {
                const response = await fetch('/gaussian_fit_manual', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        mass: parseFloat(document.getElementById('gaussMass').value),
                        T_start: parseFloat(document.getElementById('gaussTStart').value),
                        T_end: parseFloat(document.getElementById('gaussTEnd').value),
                        baseline_window: parseFloat(document.getElementById('gaussBaselineWindow').value),
                        baseline_mode: document.getElementById('gaussBaselineMode').value,
                        peak_centers: currentPeaks.map(p => p.center),
                        peak_amplitudes: currentPeaks.map(p => p.height),
                        peak_sigmas: currentPeaks.map(p => p.sigma)
                    })
                });
                const data = await response.json();
                
                if (data.success) {
                    container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="Manual Gaussian Fit">`;
                    currentManualFitResults = data;
                    
                    let peaksHtml = '<table class="results-table"><thead><tr><th>峰编号</th><th>峰中心 (K)</th><th>σ (K)</th><th>FWHM (K)</th><th>峰面积</th></tr></thead><tbody>';
                    for (const p of data.peaks) {
                        peaksHtml += `<tr><td>${p.peak_num}</td><td>${p.center.toFixed(2)}</td><td>${p.sigma.toFixed(2)}</td><td>${p.fwhm.toFixed(2)}</td><td>${p.area.toExponential(4)}</td></tr>`;
                    }
                    peaksHtml += `</tbody></table>`;
                    
                    document.getElementById('gaussResultsDetail').innerHTML = `
                        <strong>📊 手动拟合结果</strong><br>
                        基线值: ${data.baseline.toExponential(4)}<br>
                        总峰面积: ${data.total_area.toExponential(4)}<br>
                        拟合优度 R²: ${data.r2.toFixed(6)}<br><br>
                        ${peaksHtml}
                    `;
                } else {
                    container.innerHTML = `<div class="loading">错误: ${data.error}</div>`;
                }
            } catch (error) {
                container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`;
            }
        });
        
        // 保存手动拟合结果
        document.getElementById('saveManualFitBtn').addEventListener('click', async () => {
            if (!currentManualFitResults) { showMessage('请先点击"预览手动拟合"', 'error'); return; }
            
            try {
                const response = await fetch('/save_gaussian_peak', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        mass: parseFloat(document.getElementById('gaussMass').value),
                        T_start: parseFloat(document.getElementById('gaussTStart').value),
                        T_end: parseFloat(document.getElementById('gaussTEnd').value),
                        n_peaks: currentPeaks.length,
                        baseline_window: parseFloat(document.getElementById('gaussBaselineWindow').value),
                        baseline_mode: document.getElementById('gaussBaselineMode').value,
                        fit_results: currentManualFitResults
                    })
                });
                const data = await response.json();
                if (data.success) { showMessage(`已保存手动高斯拟合结果`, 'success'); refreshSavedList(); }
                else { showMessage(data.error, 'error'); }
            } catch (error) { showMessage('保存失败: ' + error.message, 'error'); }
        });
        
        // 批量分析
        document.getElementById('batchAnalyzeBtn').addEventListener('click', async () => {
            const container = document.getElementById('batchPlotContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>批量分析中...</div>';
            try {
                const response = await fetch('/batch_analyze_saved', { method: 'POST' });
                const data = await response.json();
                if (data.success) {
                    container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="Batch Results">`;
                    let tableHtml = `<table class="results-table"><thead><tr><th>质量 (amu)</th><th>峰面积</th><th>方法</th><th>温度范围 (K)</th></tr></thead><tbody>`;
                    for (const r of data.results) {
                        tableHtml += `<tr><td>${r.mass}</td><td>${r.area.toExponential(4)}</td><td>${r.method === 'gaussian' ? '高斯拟合' : '标准积分'}</td><td>${r.T_start} - ${r.T_end}</td></tr>`;
                    }
                    tableHtml += `</tbody></table>`;
                    document.getElementById('batchResultsTable').innerHTML = tableHtml;
                } else { container.innerHTML = `<div class="loading">错误: ${data.error}</div>`; }
            } catch (error) { container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`; }
        });
        
        document.getElementById('clearAllSavedBtn')?.addEventListener('click', async () => {
            const savedItems = document.querySelectorAll('#savedParamsList .saved-item');
            for (const item of savedItems) {
                const text = item.innerText;
                const match = text.match(/(\d+\.?\d*)\s*amu/);
                if (match) {
                    await fetch('/delete_saved_param', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mass: match[1] }) });
                }
            }
            showMessage('已清空所有保存的数据', 'success');
            refreshSavedList();
            document.getElementById('batchPlotContainer').innerHTML = '<div class="loading">请先保存数据</div>';
            document.getElementById('batchResultsTable').innerHTML = '';
        });
        
        document.querySelectorAll('.tab-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                const tabId = btn.dataset.tab;
                document.querySelectorAll('.tab-content').forEach(content => { content.style.display = 'none'; });
                document.getElementById(`${tabId}Tab`).style.display = 'block';
            });
        });
        
        // ==================== 多温度对比功能 ====================
        let multitempQmsFile = null;
        let multitempTempFile = null;
        
        const multitempQmsUploadBox = document.getElementById('multitempQmsUploadBox');
        const multitempTemUploadBox = document.getElementById('multitempTemUploadBox');
        const multitempQmsFileInput = document.getElementById('multitempQmsFileInput');
        const multitempTemFileInput = document.getElementById('multitempTemFileInput');
        const multitempQmsFileName = document.getElementById('multitempQmsFileName');
        const multitempTemFileName = document.getElementById('multitempTemFileName');
        
        function setupMultitempUploadBox(box, input, fileNameSpan, type) {
            box.addEventListener('click', () => input.click());
            input.addEventListener('change', (e) => {
                const file = e.target.files[0];
                if (file) {
                    fileNameSpan.textContent = file.name;
                    if (type === 'qms') multitempQmsFile = file;
                    else multitempTempFile = file;
                }
            });
            box.addEventListener('dragover', (e) => { e.preventDefault(); box.classList.add('dragover'); });
            box.addEventListener('dragleave', () => { box.classList.remove('dragover'); });
            box.addEventListener('drop', (e) => {
                e.preventDefault(); box.classList.remove('dragover');
                const file = e.dataTransfer.files[0];
                if (file) {
                    if (type === 'qms' && !file.name.endsWith('.csv')) { showMessage('请上传CSV文件', 'error'); return; }
                    if (type === 'tem' && !file.name.endsWith('.tdms')) { showMessage('请上传TDMS文件', 'error'); return; }
                    fileNameSpan.textContent = file.name;
                    if (type === 'qms') multitempQmsFile = file;
                    else multitempTempFile = file;
                }
            });
        }
        
        setupMultitempUploadBox(multitempQmsUploadBox, multitempQmsFileInput, multitempQmsFileName, 'qms');
        setupMultitempUploadBox(multitempTemUploadBox, multitempTemFileInput, multitempTemFileName, 'tem');
        
        document.getElementById('addMultitempDatasetBtn').addEventListener('click', async () => {
            const tempLabel = document.getElementById('multitempTempLabel').value.trim();
            if (!tempLabel) { showMessage('请输入温度标签', 'error'); return; }
            if (!multitempQmsFile || !multitempTempFile) { showMessage('请选择QMS和温度文件', 'error'); return; }
            const formData = new FormData();
            formData.append('temp_label', tempLabel);
            formData.append('qms_file', multitempQmsFile);
            formData.append('tem_file', multitempTempFile);
            const btn = document.getElementById('addMultitempDatasetBtn');
            btn.disabled = true;
            btn.textContent = '⏳ 添加中...';
            try {
                const response = await fetch('/add_multitemp_dataset', { method: 'POST', body: formData });
                const data = await response.json();
                if (data.success) {
                    showMessage(`成功添加数据集: ${tempLabel}`, 'success');
                    document.getElementById('multitempTempLabel').value = '';
                    multitempQmsFile = null; multitempTempFile = null;
                    multitempQmsFileName.textContent = ''; multitempTemFileName.textContent = '';
                    refreshMultitempDatasets();
                } else { showMessage(data.error, 'error'); }
            } catch (error) { showMessage('添加失败: ' + error.message, 'error'); }
            finally { btn.disabled = false; btn.textContent = '➕ 添加数据集'; }
        });
        
        async function refreshMultitempDatasets() {
            try {
                const response = await fetch('/get_multitemp_datasets');
                const data = await response.json();
                const datasetsList = document.getElementById('multitempDatasetsList');
                const datasetSelect = document.getElementById('multitempDatasetSelect');
                const gaussDatasetSelect = document.getElementById('multitempGaussDatasetSelect');
                if (data.datasets && data.datasets.length > 0) {
                    datasetsList.innerHTML = data.datasets.map(d => `<div class="saved-item">📁 ${d}<span class="remove" onclick="removeMultitempDataset('${d}')">✕</span></div>`).join('');
                    datasetSelect.innerHTML = '<option value="">-- 选择数据集 --</option>' + data.datasets.map(d => `<option value="${d}">${d}</option>`).join('');
                    gaussDatasetSelect.innerHTML = '<option value="">-- 选择数据集 --</option>' + data.datasets.map(d => `<option value="${d}">${d}</option>`).join('');
                } else {
                    datasetsList.innerHTML = '<div class="info-note">暂无添加的数据集</div>';
                    datasetSelect.innerHTML = '<option value="">-- 请先添加数据集 --</option>';
                    gaussDatasetSelect.innerHTML = '<option value="">-- 请先添加数据集 --</option>';
                }
                refreshMultitempSavedPeaks(data.saved_peaks);
            } catch (error) { console.error('刷新失败:', error); }
        }
        
        window.removeMultitempDataset = async function(tempLabel) {
            try {
                await fetch('/delete_multitemp_peak', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ temp_label: tempLabel }) });
                refreshMultitempDatasets();
                showMessage(`已删除 ${tempLabel} 的数据`, 'success');
            } catch (error) { showMessage('删除失败: ' + error.message, 'error'); }
        };
        
        function refreshMultitempSavedPeaks(savedPeaks) {
            const container = document.getElementById('multitempSavedPeaksList');
            if (savedPeaks && Object.keys(savedPeaks).length > 0) {
                container.innerHTML = Object.values(savedPeaks).map(p => {
                    const methodTag = p.method === 'gaussian' ? '📈高斯' : '📊标准';
                    return `<div class="saved-item">${methodTag} ${p.display_temp || p.temp_label}K - Mass ${p.mass}<span style="margin-left:10px;font-size:11px;">面积: ${p.area.toExponential(3)}</span><span class="remove" onclick="deleteMultitempPeak('${p.temp_label}')">✕</span></div>`;
                }).join('');
                container.innerHTML += '<div style="margin-top:10px;">共 ' + Object.keys(savedPeaks).length + ' 个数据已保存</div>';
            } else { container.innerHTML = '<div class="info-note">暂无保存的数据</div>'; }
        }
        
        window.deleteMultitempPeak = async function(tempLabel) {
            try {
                const response = await fetch('/delete_multitemp_peak', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ temp_label: tempLabel }) });
                if (response.ok) { showMessage(`已删除`, 'success'); refreshMultitempDatasets(); }
            } catch (error) { showMessage('删除失败: ' + error.message, 'error'); }
        };
        
        // 标准积分预览
        document.getElementById('previewMultitempPeakBtn').addEventListener('click', async () => {
            const tempLabel = document.getElementById('multitempDatasetSelect').value;
            if (!tempLabel) { showMessage('请先选择数据集', 'error'); return; }
            const container = document.getElementById('multitempPreviewContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>预览中...</div>';
            try {
                const response = await fetch('/preview_multitemp_peak', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        temp_label: tempLabel,
                        mass: parseFloat(document.getElementById('multitempMass').value),
                        T_start: parseFloat(document.getElementById('multitempTStart').value),
                        T_end: parseFloat(document.getElementById('multitempTEnd').value),
                        baseline_window: parseFloat(document.getElementById('multitempBaselineWindow').value),
                        baseline_mode: document.getElementById('multitempBaselineMode').value
                    })
                });
                const data = await response.json();
                if (data.success) { container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="Preview">`; }
                else { container.innerHTML = `<div class="loading">错误: ${data.error}</div>`; }
            } catch (error) { container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`; }
        });
        
        document.getElementById('saveMultitempPeakBtn').addEventListener('click', async () => {
            const tempLabel = document.getElementById('multitempDatasetSelect').value;
            if (!tempLabel) { showMessage('请先选择数据集', 'error'); return; }
            const displayTemp = document.getElementById('multitempDisplayTemp').value;
            if (!displayTemp) { showMessage('请输入显示温度', 'error'); return; }
            try {
                const response = await fetch('/save_multitemp_peak', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        temp_label: tempLabel,
                        mass: parseFloat(document.getElementById('multitempMass').value),
                        T_start: parseFloat(document.getElementById('multitempTStart').value),
                        T_end: parseFloat(document.getElementById('multitempTEnd').value),
                        baseline_window: parseFloat(document.getElementById('multitempBaselineWindow').value),
                        baseline_mode: document.getElementById('multitempBaselineMode').value,
                        display_temp: parseFloat(displayTemp)
                    })
                });
                const data = await response.json();
                if (data.success) { showMessage(`已保存 ${tempLabel} (${displayTemp}K) 的数据`, 'success'); refreshMultitempDatasets(); }
                else { showMessage(data.error, 'error'); }
            } catch (error) { showMessage('保存失败: ' + error.message, 'error'); }
        });
        
        // 高斯拟合预览（多温度）
        document.getElementById('previewMultitempGaussBtn').addEventListener('click', async () => {
            const tempLabel = document.getElementById('multitempGaussDatasetSelect').value;
            if (!tempLabel) { showMessage('请先选择数据集', 'error'); return; }
            const container = document.getElementById('multitempGaussPreviewContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>拟合中...</div>';
            try {
                const response = await fetch('/preview_multitemp_gaussian', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        temp_label: tempLabel,
                        mass: parseFloat(document.getElementById('multitempGaussMass').value),
                        T_start: parseFloat(document.getElementById('multitempGaussTStart').value),
                        T_end: parseFloat(document.getElementById('multitempGaussTEnd').value),
                        n_peaks: parseInt(document.getElementById('multitempGaussNPeaks').value),
                        baseline_window: parseFloat(document.getElementById('multitempGaussBaselineWindow').value),
                        baseline_mode: document.getElementById('multitempGaussBaselineMode').value
                    })
                });
                const data = await response.json();
                if (data.success) {
                    container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="Gaussian Fit">`;
                    currentMultitempGaussResults = data;
                } else { container.innerHTML = `<div class="loading">错误: ${data.error}</div>`; }
            } catch (error) { container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`; }
        });
        
        document.getElementById('saveMultitempGaussBtn').addEventListener('click', async () => {
            const tempLabel = document.getElementById('multitempGaussDatasetSelect').value;
            if (!tempLabel) { showMessage('请先选择数据集', 'error'); return; }
            if (!currentMultitempGaussResults) { showMessage('请先点击"预览拟合"进行拟合', 'error'); return; }
            const displayTemp = document.getElementById('multitempGaussDisplayTemp').value;
            if (!displayTemp) { showMessage('请输入显示温度', 'error'); return; }
            try {
                const response = await fetch('/save_multitemp_gaussian', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        temp_label: tempLabel,
                        mass: parseFloat(document.getElementById('multitempGaussMass').value),
                        T_start: parseFloat(document.getElementById('multitempGaussTStart').value),
                        T_end: parseFloat(document.getElementById('multitempGaussTEnd').value),
                        n_peaks: parseInt(document.getElementById('multitempGaussNPeaks').value),
                        baseline_window: parseFloat(document.getElementById('multitempGaussBaselineWindow').value),
                        baseline_mode: document.getElementById('multitempGaussBaselineMode').value,
                        display_temp: parseFloat(displayTemp),
                        fit_results: currentMultitempGaussResults
                    })
                });
                const data = await response.json();
                if (data.success) { showMessage(`已保存 ${tempLabel} (${displayTemp}K) 的高斯拟合结果`, 'success'); refreshMultitempDatasets(); }
                else { showMessage(data.error, 'error'); }
            } catch (error) { showMessage('保存失败: ' + error.message, 'error'); }
        });
        
        // 多温度对比
        document.getElementById('compareMultitempBtn').addEventListener('click', async () => {
            const container = document.getElementById('multitempCompareContainer');
            container.innerHTML = '<div class="loading"><div class="spinner"></div>对比分析中...</div>';
            try {
                const response = await fetch('/compare_multitemp_results', { method: 'POST' });
                const data = await response.json();
                if (data.success) {
                    container.innerHTML = `<img src="data:image/png;base64,${data.image}" alt="Comparison">`;
                    let tableHtml = `<table class="results-table"><thead><tr><th>辐照温度 (K)</th><th>质量 (amu)</th><th>峰面积</th><th>方法</th></tr></thead><tbody>`;
                    for (const r of data.results) {
                        tableHtml += `<tr><td>${r.display_temp}</td><td>${r.mass}</td><td>${r.area.toExponential(4)}</td><td>${r.method === 'gaussian' ? '高斯拟合' : '标准积分'}</td></tr>`;
                    }
                    tableHtml += `</tbody></table>`;
                    document.getElementById('multitempCompareTable').innerHTML = tableHtml;
                } else { container.innerHTML = `<div class="loading">错误: ${data.error}</div>`; }
            } catch (error) { container.innerHTML = `<div class="loading">请求失败: ${error.message}</div>`; }
        });
        
        document.getElementById('clearMultitempAllBtn').addEventListener('click', async () => {
            try {
                const response = await fetch('/clear_multitemp_all', { method: 'POST' });
                if (response.ok) {
                    showMessage('已清空所有数据集', 'success');
                    refreshMultitempDatasets();
                    document.getElementById('multitempPreviewContainer').innerHTML = '<div class="loading">选择数据集并点击"预览峰"</div>';
                    document.getElementById('multitempGaussPreviewContainer').innerHTML = '<div class="loading">选择数据集并点击"预览拟合"</div>';
                    document.getElementById('multitempCompareContainer').innerHTML = '<div class="loading">请先保存数据</div>';
                    document.getElementById('multitempCompareTable').innerHTML = '';
                }
            } catch (error) { showMessage('清空失败: ' + error.message, 'error'); }
        });
        
        // 子标签页切换
        document.querySelectorAll('.sub-tab-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                document.querySelectorAll('.sub-tab-btn').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                const subtabId = btn.dataset.subtab;
                document.querySelectorAll('.subtab-content').forEach(content => { content.style.display = 'none'; });
                document.getElementById(`${subtabId}_subtab`).style.display = 'block';
            });
        });
