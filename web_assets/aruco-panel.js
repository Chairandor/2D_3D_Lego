// AR 面板沿用主工作台的模式切换、模型查看器和任务状态。
const $ = id => document.getElementById(id);
const directions = document.querySelectorAll('#arucoWorkflow [data-direction]');
let state = {}, previewUrl = '', timer, imageTimer, disposed = false;

async function request(path, body) {
  const response = await fetch(path, body === undefined ? {cache: 'no-store'} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '请求失败');
  return data;
}

function notice(text = '', error = false) {
  $('arNotice').replaceChildren();
  if (!text) return;
  const node = document.createElement('div');
  node.className = 'notice ' + (error ? 'error' : 'warning');
  node.textContent = text;
  $('arNotice').append(node);
}

function mountPreview(url, force = false) {
  if (!force && url === previewUrl) return;
  const old = $('arModelView').querySelector('.model-preview');
  if (old) window.unmountModelPreview?.(old);
  $('arModelView').replaceChildren();
  previewUrl = url;
  const view = document.createElement('div');
  if (url) {
    view.className = 'model-preview';
    view.dataset.modelFormat = 'glb';
    view.dataset.autoRotate = 'false';
    view.dataset.modelUrl = url;
    view.textContent = '正在加载乐高模型……';
  } else {
    view.className = 'ar-placeholder';
    view.textContent = state.phase === 'preparing' ? '正在读取零件和颜色……' : '选择模型后在此预览';
  }
  $('arModelView').append(view);
  window.mountModelPreviews?.();
}

function link(id, url, name) {
  $(id).hidden = !url;
  if (url) {
    $(id).href = url;
    if (name) $(id).download = name;
  }
}

function updateScaleFields() {
  $('arWidthSetting').hidden = $('arScaleMode').value === 'actual';
  $('arFitWidth').disabled = state.running || $('arWidthSetting').hidden;
}

function renderGesture(camera, gesture) {
  const enabled = state.options?.gestures !== false;
  const streaming = state.running && camera.camera_opened;
  const pointing = streaming && enabled ? gesture.current_direction : '';
  const rotating = streaming && enabled && gesture.is_rotating ? gesture.active_direction : '';
  const direction = rotating || pointing;
  for (const item of directions) {
    const lit = item.dataset.direction === direction;
    item.classList.toggle('pointing', lit && !rotating);
    item.classList.toggle('rotating', lit && Boolean(rotating));
    item.setAttribute('aria-current', String(lit));
  }
  let status = '等待指向';
  if (!enabled) status = '手势控制已关闭';
  else if (!streaming) status = '等待相机';
  else if (rotating) status = '正在旋转';
  else if (pointing) status = '保持指向';
  else if (gesture.pointing_state === 'ambiguous') status = '请只朝一个方向指';
  if ($('arGestureState').textContent !== status) $('arGestureState').textContent = status;
}

function render(data) {
  const returningToNormal = state.easter_mode && !data.easter_mode;
  state = data;
  if (returningToNormal) {
    const options = state.options || {};
    $('arScaleMode').value = options.actual_size ? 'actual' : 'custom';
    for (const [id, key] of [['arMarkerId', 'marker_id'], ['arMarkerSize', 'marker_size_cm'], ['arFitWidth', 'fit_width_cm'], ['arGestureSpeed', 'gesture_speed'], ['arCameraSource', 'camera_source']]) {
      if (options[key] !== undefined) $(id).value = options[key];
    }
    $('arGestures').checked = options.gestures !== false;
    $('arSkeleton').checked = options.show_skeleton !== false;
  }
  window.arucoState = state;
  const camera = state.camera || {};
  const gesture = camera.gesture || {};
  $('arSettingsTitle').textContent = state.easter_mode ? '模型与 AR 设置' : 'LDraw 模型与 AR 设置';
  $('arPreviewTitle').textContent = state.easter_mode ? 'ArUco 预览' : 'ArUco 乐高预览';
  $('arEaster').disabled = state.running && (state.phase !== 'running' || state.board_mode);
  $('arEaster').hidden = window.uiMode !== 'ar';
  for (const id of ['arMarkerId', 'arMarkerSize', 'arScaleMode']) $(id).closest('.ar-fields > div').hidden = !!state.easter_mode;
  $('arEasterInstructions').hidden = !state.easter_mode;
  $('arPointingInstructions').hidden = !!state.easter_mode;
  $('arEasterState').textContent = camera.easter?.hint || '模型就绪后点击「启动摄像头 AR」';
  $('arEasterReset').disabled = !state.running || state.phase !== 'running';
  $('arGestures').closest('label').hidden = !!state.easter_mode;
  $('arGestureSpeed').hidden = !!state.easter_mode;
  $('arResetRotation').hidden = !!state.easter_mode;
  if (state.easter_mode) $('arScaleMode').value = 'custom';
  document.querySelector('label[for="arGestureSpeed"]').hidden = !!state.easter_mode;
  $('arBadge').textContent = state.message || '就绪';
  if (window.uiMode === 'ar') $('badge').textContent = 'AR · ' + (state.message || '就绪');
  $('arModelName').textContent = state.model_name || '尚未选择模型';
  $('arSourcePath').textContent = state.model_path || '';
  $('arLog').textContent = state.logs || '等待任务……';
  $('arCameraLabel').textContent = !state.running ? '尚未启动' : !camera.camera_opened ? '连接中'
    : state.easter_mode ? '动作跟随中' : camera.marker_tracked ? '已识别标记' : '寻找标记';
  for (const id of ['arChoose', 'arLoadExample', 'arExamples', 'arCameraSource', 'arMarkerId', 'arMarkerSize', 'arScaleMode', 'arGestures', 'arSkeleton', 'arGestureSpeed']) $(id).disabled = state.running;
  if (state.easter_mode) $('arScaleMode').disabled = true;
  updateScaleFields();
  $('arStart').disabled = state.running || !state.preview_url;
  $('arStop').disabled = !state.running;
  $('arResetRotation').disabled = !state.running || state.phase !== 'running';
  mountPreview(state.preview_url || '');
  const preview = $('arModelView').querySelector('.model-preview');
  if (preview) window.setModelPreviewRotation?.(preview, gesture.rotation_ar || [[1,0,0],[0,1,0],[0,0,1]]);
  renderGesture(camera, gesture);
  link('arDownloadModel', state.model_url, state.model_name);
  link('arDownloadPreview', state.preview_url, 'preview.glb');
  link('arSnapshot', state.snapshot_url);
  notice(state.error || '', !!state.error);
  if (!state.frame_available || !state.running) {
    clearTimeout(imageTimer);
    imageTimer = null;
    $('arVideo').hidden = true;
    $('arVideo').removeAttribute('src');
    $('arVideoPlaceholder').hidden = false;
    $('arVideoPlaceholder').textContent = state.running ? '正在连接相机……' : state.easter_mode ? '启动摄像头后，模型显示在画面中央' : '启动摄像头后，将打印码完整放在画面内';
  } else if (!imageTimer && window.uiMode === 'ar') updateImage();
}

function updateImage() {
  if (disposed || !state.running || !state.frame_available || window.uiMode !== 'ar') { imageTimer = null; return; }
  $('arVideo').hidden = false;
  $('arVideoPlaceholder').hidden = true;
  $('arVideo').src = '/api/ar/file?kind=frame&t=' + Date.now();
  imageTimer = setTimeout(updateImage, 200);
}

async function refresh() {
  clearTimeout(timer);
  try { render(await request('/api/ar/status')); }
  catch (error) { notice('AR 状态读取失败：' + error.message, true); }
  if (!disposed && (window.uiMode === 'ar' || state.running)) timer = setTimeout(refresh, 650);
}

async function act(path, body) {
  try { notice(); render(await request(path, body)); await refresh(); }
  catch (error) { notice(error.message, true); }
}

$('arChoose').onclick = () => $('arModelFile').click();
$('arModelFile').onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (!/\.(ldr|mpd)$/i.test(file.name)) throw new Error('请选择 .ldr 或 .mpd 文件');
    if (file.size > 32 * 1024 * 1024) throw new Error('模型不能超过 32 MB');
    $('arChoose').disabled = true;
    $('arModelName').textContent = '正在上传 ' + file.name + '……';
    const data = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(',')[1]);
      reader.onerror = () => reject(new Error('无法读取文件'));
      reader.readAsDataURL(file);
    });
    await act('/api/ar/upload', {name: file.name, data});
  } catch (error) { notice(error.message, true); }
  finally { $('arChoose').disabled = !!state.running; event.target.value = ''; }
};
$('arLoadExample').onclick = () => act('/api/ar/select', {path: $('arExamples').value});
$('arScaleMode').onchange = updateScaleFields;
$('arStart').onclick = () => {
  const fields = ['arMarkerId', 'arMarkerSize', 'arGestureSpeed'];
  const actualSize = $('arScaleMode').value === 'actual';
  if (!actualSize) fields.push('arFitWidth');
  if (fields.some(id => !$(id).reportValidity())) return;
  act('/api/ar/start', {marker_id: $('arMarkerId').value,
    camera_source: $('arCameraSource').value,
    marker_size_cm: $('arMarkerSize').value, actual_size: actualSize,
    ...(actualSize ? {} : {fit_width_cm: $('arFitWidth').value}),
    gestures: $('arGestures').checked, show_skeleton: $('arSkeleton').checked, gesture_speed: $('arGestureSpeed').value});
};
$('arStop').onclick = () => act('/api/ar/stop', {});
$('arResetRotation').onclick = () => act('/api/ar/reset-rotation', {});
$('arEaster').onclick = () => {
  if (state.easter_mode) $('arEasterInstructions').scrollIntoView({behavior: 'smooth', block: 'center'});
  else act('/api/ar/easter', {});
};
$('arEasterReset').onclick = () => act('/api/ar/reset-rotation', {});
$('arEasterExit').onclick = () => act('/api/ar/easter/exit', {});
$('arResetView').onclick = () => mountPreview(previewUrl, true);
const videoCard = $('arVideoCard');
const videoDialog = $('arVideoDialog');
const enlarge = $('arEnlarge');
enlarge.onclick = () => {
  if (videoDialog.open) {
    videoDialog.close();
    return;
  }
  videoDialog.append(videoCard);
  enlarge.textContent = '还原';
  enlarge.setAttribute('aria-label', '还原实时 AR 画面');
  enlarge.setAttribute('aria-expanded', 'true');
  videoDialog.showModal();
  enlarge.focus();
};
videoDialog.addEventListener('close', () => {
  $('arVideoHome').append(videoCard);
  enlarge.textContent = '放大';
  enlarge.setAttribute('aria-label', '放大实时 AR 画面');
  enlarge.setAttribute('aria-expanded', 'false');
  enlarge.focus({preventScroll: true});
});
$('modeArButton').onclick = () => window.setPipelineMode?.('ar');
window.addEventListener('pipeline-mode-change', () => { $('arEaster').hidden = window.uiMode !== 'ar'; if (window.uiMode === 'ar') refresh(); });
window.addEventListener('beforeunload', () => { disposed = true; clearTimeout(timer); clearTimeout(imageTimer); });
$('arVideo').onload = () => { $('arVideo').dataset.frameLoaded = '1'; };

try {
  const bootstrap = await request('/api/ar/bootstrap');
  $('arExamples').replaceChildren(...bootstrap.presets.map(preset => new Option(preset.label, preset.path)));
  $('arLoadExample').disabled = !bootstrap.presets.length;
  if (!bootstrap.available) notice('未找到 AR 运行环境，请先完成本机 AR 环境配置。', true);
  const initial = await request('/api/ar/status');
  const options = initial.options || {};
  $('arScaleMode').value = options.actual_size ? 'actual' : 'custom';
  for (const [id, key] of [['arMarkerId', 'marker_id'], ['arMarkerSize', 'marker_size_cm'], ['arFitWidth', 'fit_width_cm']]) {
    if (options[key] !== undefined) $(id).value = options[key];
  }
  $('arGestures').checked = options.gestures !== false;
  $('arSkeleton').checked = options.show_skeleton !== false;
  $('arGestureSpeed').value = options.gesture_speed || options.gesture_angle || 60;
  $('arCameraSource').value = options.camera_source || 'gemini';
  render(initial);
  if (window.uiMode === 'ar' || state.running) refresh();
} catch (error) { notice('AR 面板初始化失败：' + error.message, true); }
