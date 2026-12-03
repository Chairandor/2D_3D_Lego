(() => {
  const el = (name) => document.getElementById(`arch-${name}`);
  const examples = Array.from(document.querySelectorAll('[data-arch-example]'));
  const activeJobKey = 'architecture.lastJob.v1';
  let busy = false;
  let configured = false;
  let selectedImage = null;
  let jobId = null;
  let jobSource = null;
  let view = null;
  let generation = 0;
  const apiRoot = '/api/architecture';
  const statusMessages = {
    queued: '已排队，等待处理。', analyzing: '正在识别照片中的建筑。',
    planning: '正在根据照片识别结果编写并校验搭建参数。',
    reviewing: '正在校验比例设计，并将积木预览与原照片比对。',
    building: '正在搭建积木并导出模型。',
  };

  function setStatus(message, state = '') {
    el('status').textContent = message;
    el('status').dataset.state = state;
  }
  function toggleControls() {
    el('submit').disabled = busy || !configured || !selectedImage;
    el('retry').disabled = busy || !configured;
    el('photo').disabled = busy;
    const hasFile = el('photo').files.length > 0;
    el('clear').hidden = !hasFile;
    el('clear').disabled = busy;
    el('examples').hidden = hasFile;
    for (const button of examples) button.disabled = busy || hasFile;
  }
  function displaySource(source, id = null) {
    const labels = {house:'住宅示例参数',library:'图书馆示例参数'};
    const label = source?.kind === 'photo' ? `输入照片 · ${source.name}` :
      source?.kind === 'reviewed_photo' ? `照片精修版（本地 Codex 编参） · ${source.name}` :
      source?.kind === 'example' ? labels[source.name] : '';
    const origin = el('origin');
    origin.textContent = label || (id ? `历史任务 · ${id.slice(0, 8)}` : '');
    origin.hidden = !origin.textContent;
  }
  function remember(id, source) {
    const url = new URL(location.href);
    if (id) url.searchParams.set('architecture_job', id);
    else url.searchParams.delete('architecture_job');
    if (url.href !== location.href) history.replaceState(history.state, '', url);
    try {
      if (id) sessionStorage.setItem(activeJobKey, JSON.stringify({id,source}));
      else sessionStorage.removeItem(activeJobKey);
    } catch { /* Storage may be disabled by the browser. */ }
  }
  async function request(path, options) {
    const response = await fetch(path, {cache:'no-store', ...options});
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data.error || `请求失败（${response.status}）`);
      error.status = response.status;
      throw error;
    }
    return data;
  }
  async function loadConfig() {
    try {
      const config = await request(`${apiRoot}/config`);
      configured = config.configured === true;
      el('config').textContent = configured ? '点击生成后，照片会发给服务器配置的视觉模型。' : '服务端尚未配置视觉模型。可先用下方示例参数搭建。';
    } catch (error) {
      configured = false;
      el('config').textContent = error.status === 503 ? error.message : '无法读取视觉模型配置，请检查服务连接。';
    }
    toggleControls();
  }
  const buildingTab = el('tab-building');
  const nativeNav = buildingTab.closest('.mode-switch');
  const modeURL = new URL(location.href);
  const initialMode = modeURL.searchParams.get('mode') || document.body.dataset.defaultMode;
  if (!modeURL.hash && initialMode === 'architecture') {
    modeURL.hash = 'architecture';
    history.replaceState(history.state, '', modeURL);
  }
  let previousMode = 'image';

  function selectBuilding() {
    if (window.uiMode && window.uiMode !== 'architecture') previousMode = window.uiMode;
    nativeNav.querySelectorAll('button.active').forEach(button => button.classList.remove('active'));
    buildingTab.classList.add('active');
    window.uiMode = 'architecture';
  }
  function switchMode() {
    const active = location.hash === '#architecture';
    document.body.classList.toggle('arch-active', active);
    document.body.classList.toggle('arch-legacy-active', active && !nativeNav);
    el('workspace').hidden = !active;
    if (active) buildingTab.setAttribute('aria-current', 'page');
    else buildingTab.removeAttribute('aria-current');
    if (nativeNav) {
      buildingTab.classList.toggle('active', active);
      if (active) {
        selectBuilding();
        window.dispatchEvent(new CustomEvent('pipeline-mode-change', {detail:{mode:'architecture'}}));
      } else if (window.uiMode === 'architecture') {
        window.uiMode = previousMode;
        window.setPipelineMode?.(previousMode);
      }
    } else if (active) el('tab-original').removeAttribute('aria-current');
    else el('tab-original').setAttribute('aria-current', 'page');
    if (active) loadConfig();
  }
  if (nativeNav) {
    buildingTab.addEventListener('click', () => { location.hash = 'architecture'; });
    // Let the clicked upstream button handle its own mode, including its side effects.
    nativeNav.addEventListener('click', (event) => {
      const button = event.target.closest('button');
      if (!button || button === buildingTab || location.hash !== '#architecture') return;
      const url = new URL(location.href);
      url.hash = '';
      if (url.searchParams.get('mode') === 'architecture') url.searchParams.delete('mode');
      history.pushState(null, '', url);
      window.uiMode = previousMode;
      switchMode();
    }, true);
    // The upstream modules finish bootstrapping asynchronously after a deep link.
    window.addEventListener('pipeline-mode-change', (event) => {
      if (location.hash === '#architecture' && event.detail?.mode !== 'architecture') selectBuilding();
    });
  }
  window.addEventListener('hashchange', switchMode);
  switchMode();

  let imageUrl = null;
  function selectFile() {
    jobId = null;
    jobSource = null;
    remember(null);
    resetView();
    displaySource(null);
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    imageUrl = null;
    const file = el('photo').files[0];
    selectedImage = file && file.size <= 8 * 1024 * 1024 ? file : null;
    el('source').hidden = !selectedImage;
    el('source').removeAttribute('src');
    if (selectedImage) {
      imageUrl = URL.createObjectURL(selectedImage);
      el('source').src = imageUrl;
      displaySource({kind:'photo',name:selectedImage.name});
      setStatus('照片已选好，点击「从照片生成」开始分析。');
    } else if (file) setStatus('照片超过 8 MiB，请选择较小的文件。', 'failed');
    else setStatus('选择照片或运行示例以生成模型。');
    toggleControls();
  }
  el('photo').addEventListener('change', selectFile);
  el('clear').addEventListener('click', () => {
    el('photo').value = '';
    selectFile();
  });
  function fileData(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(',')[1]);
      reader.onerror = () => reject(new Error('无法读取本地照片。'));
      reader.readAsDataURL(file);
    });
  }
  function resetView() {
    generation++;
    view?.dispose();
    view = null;
    el('viewer').querySelector('canvas')?.remove();
    el('front').hidden = true;
    el('controls').hidden = true;
    el('results').hidden = true;
    el('retry').hidden = true;
    el('links').replaceChildren();
    for (const name of ['observation','review']) {
      el(name).textContent = '';
      el(name).hidden = true;
    }
    el('fallback').hidden = true;
    el('fallback').removeAttribute('src');
  }
  async function submit(example = null) {
    if (busy || (example && el('photo').files.length) || (!example && (!selectedImage || !configured))) return;
    busy = true;
    jobId = null;
    jobSource = example ? {kind:'example',name:example} : {kind:'photo',name:selectedImage.name};
    remember(null);
    resetView();
    displaySource(jobSource);
    toggleControls();
    setStatus('正在提交任务…');
    try {
      const payload = example ? {example} : {name:selectedImage.name, data:await fileData(selectedImage)};
      const task = await request(`${apiRoot}/jobs`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      jobId = task.id;
      remember(jobId, jobSource);
      await monitor(jobId);
    } catch (error) {
      setStatus(error.message, 'failed');
      busy = false;
      toggleControls();
    }
  }
  el('submit').addEventListener('click', () => submit());
  for (const button of examples) button.addEventListener('click', () => submit(button.dataset.archExample));

  el('retry').addEventListener('click', async () => {
    if (busy || !configured || el('retry').hidden || !jobId) return;
    const parent = jobId;
    busy = true;
    toggleControls();
    setStatus('正在提交这张照片的重试任务…');
    try {
      const task = await request(`${apiRoot}/jobs/${parent}/retry`, {
        method:'POST', headers:{'Content-Type':'application/json'}, body:'{}',
      });
      if (task.parent_job !== parent || task.source?.sha256 !== jobSource?.sha256) {
        throw new Error('重试任务与原照片不匹配。');
      }
      jobId = task.id;
      jobSource = task.source;
      resetView();
      remember(jobId, jobSource);
      await monitor(jobId);
    } catch (error) {
      setStatus(error.message, 'failed');
      busy = false;
      toggleControls();
    }
  });

  async function monitor(id, failures = 0) {
    try {
      const state = await request(`${apiRoot}/jobs/${encodeURIComponent(id)}`);
      if (jobId !== id) return;
      if (state.id !== id) throw new Error('返回的任务编号不匹配，请刷新后重试。');
      if (state.source) jobSource = state.source;
      displaySource(jobSource, id);
      if (state.status === 'done') {
        setStatus(`已生成 ${state.part_count.toLocaleString('zh-CN')} 块积木。`);
        showFiles(state.files);
      } else if (state.status === 'failed') {
        setStatus(state.error || '生成失败，请重新提交。', 'failed');
        el('retry').hidden = !(jobSource?.kind === 'photo' && jobSource.sha256);
        if (state.files) showFiles(state.files, true);
      } else if (Object.prototype.hasOwnProperty.call(statusMessages, state.status)) {
        setStatus(statusMessages[state.status]);
        setTimeout(() => monitor(id), 1400);
        return;
      } else throw new Error('任务状态无法识别。');
    } catch (error) {
      if (jobId !== id) return;
      if (!error.status && failures < 3) {
        setStatus('暂时无法读取任务，正在重新连接。');
        setTimeout(() => monitor(id, failures + 1), 2000 * (failures + 1));
        return;
      }
      setStatus(error.message, 'failed');
      if (error.status === 404) remember(null);
    }
    busy = false;
    toggleControls();
  }
  function showFiles(files, failed = false) {
    const id = jobId;
    function fileURL(path) {
      if (!path) return null;
      const url = new URL(path, location.origin);
      return url.origin === location.origin && url.pathname.startsWith(`${apiRoot}/jobs/${id}/files/`) ? url : null;
    }
    const analysis = {observations:'照片识别 JSON',design:failed ? '待修正的比例设计 JSON' : '比例设计 JSON',review:'预览比对 JSON'};
    const labels = failed ? {...analysis,validation:'校验记录 JSON'} :
      {mpd:'下载 MPD',glb:'下载 GLB',...analysis,parameters:'建筑参数 JSON',bom:'零件清单 CSV'};
    const urls = {};
    for (const [key, label] of Object.entries(labels)) {
      const url = fileURL(files[key]);
      if (!url) continue;
      const a = document.createElement('a');
      a.textContent = label;
      a.href = url.href;
      a.download = url.pathname.split('/').pop();
      el('links').append(a);
      urls[key] = url.href;
    }
    const preview = !failed && fileURL(files.preview);
    el('results').hidden = !preview && Object.keys(urls).length === 0;
    el('viewer').hidden = !urls.glb && !preview;
    if (urls.observations) {
      request(urls.observations).then(observations => {
        if (jobId !== id || typeof observations.description !== 'string' || !observations.description.trim()) return;
        el('observation').textContent = `照片识别 · ${observations.description}`;
        el('observation').hidden = false;
      }).catch(() => { /* The JSON download remains available for inspection. */ });
    }
    if (urls.review) {
      request(urls.review).then(review => {
        const result = {
          accept:review.revised === true ? '修正后预览比对通过' : '预览比对通过',
          revise:'已根据预览比对修正设计',
          needs_review:'预览仍有差异',
        }[review.decision];
        if (jobId !== id || !result) return;
        el('review').textContent = review.reason ? `${result} · ${review.reason}` : result;
        el('review').hidden = false;
      }).catch(() => { /* The JSON download remains available for inspection. */ });
    }
    const fallback = el('fallback');
    if (preview) {
      fallback.src = preview.href;
      fallback.hidden = false;
    }
    if (urls.glb) showModel(urls.glb);
  }
  el('front').addEventListener('click', () => view?.front());
  async function showModel(url) {
    const token = generation;
    const holder = el('viewer');
    const message = el('view-message');
    message.hidden = !el('fallback').hidden;
    message.textContent = '正在加载三维模型…';
    let renderer, controls, observer, model;
    const dispose = () => {
      observer?.disconnect();
      controls?.dispose();
      const resources = new Set();
      model?.traverse((node) => {
        if (node.geometry) resources.add(node.geometry);
        for (const mat of [].concat(node.material || [])) resources.add(mat);
      });
      for (const resource of resources) resource.dispose();
      renderer?.dispose();
      renderer?.domElement.remove();
    };
    try {
      const [THREE,{GLTFLoader},{OrbitControls}] = await Promise.all([
        import('three'), import('three/addons/loaders/GLTFLoader.js'), import('three/addons/controls/OrbitControls.js')]);
      if (generation !== token) return;
      renderer = new THREE.WebGLRenderer({antialias:true,alpha:true});
      renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
      holder.append(renderer.domElement);
      model = (await new GLTFLoader().loadAsync(url)).scene;
      if (generation !== token) { dispose(); return; }
      const scene = new THREE.Scene();
      scene.add(model, new THREE.HemisphereLight(0xffffff,0xdde1da,2));
      const light = new THREE.DirectionalLight(0xffffff,2.5);
      light.position.set(-3,6,5);
      scene.add(light);
      const box = new THREE.Box3().setFromObject(model);
      const center = box.getCenter(new THREE.Vector3());
      const size = box.getSize(new THREE.Vector3());
      const radius = Math.max(size.length(),0.001);
      const camera = new THREE.OrthographicCamera(-1,1,1,-1,radius/10000,radius*50);
      controls = new OrbitControls(camera, renderer.domElement);
      controls.minZoom = 0.2;
      controls.maxZoom = 32;
      const draw = () => renderer.render(scene,camera);
      controls.addEventListener('change',draw);
      const resize = () => {
        const w = holder.clientWidth, h = holder.clientHeight;
        if (!w || !h) return;
        const aspect = w/h;
        const extent = Math.max(size.y,size.x/aspect,radius*0.05)*0.55;
        Object.assign(camera,{top:extent,bottom:-extent,left:-extent*aspect,right:extent*aspect});
        renderer.setSize(w,h,false);
        camera.updateProjectionMatrix();
        draw();
      };
      const front = () => {
        controls.target.copy(center);
        camera.position.copy(center);
        camera.position.z += radius*2;
        camera.zoom = 1;
        camera.up.set(0,1,0);
        controls.update();
        resize();
      };
      observer = new ResizeObserver(resize);
      observer.observe(holder);
      view = {front,dispose};
      front();
      el('fallback').hidden = true;
      message.hidden = true;
      el('front').hidden = false;
      el('controls').hidden = false;
    } catch {
      dispose();
      if (generation === token) {
        const fallback = el('fallback');
        fallback.hidden = !fallback.hasAttribute('src');
        message.hidden = !fallback.hidden;
        message.textContent = '可下载 MPD 或 GLB 查看模型。';
      }
    }
  }
  el('photo').value = '';
  try {
    const raw = sessionStorage.getItem(activeJobKey);
    if (raw && /^[a-f0-9]{32}$/.test(raw)) jobId = raw;
    else if (raw) {
      const saved = JSON.parse(raw);
      if (/^[a-f0-9]{32}$/.test(saved.id)) {
        jobId = saved.id;
        jobSource = saved.source;
      }
    }
  } catch { /* Optional persistence. */ }
  const linkedJobId = new URLSearchParams(location.search).get('architecture_job');
  if (linkedJobId && /^[a-f0-9]{32}$/.test(linkedJobId)) {
    if (jobId !== linkedJobId) jobSource = null;
    jobId = linkedJobId;
  }
  if (jobId) { busy = true; toggleControls(); monitor(jobId); }
})();
