"""Full visual control of a captured page: element edits and Three.js scene edits.

CONTROL_RUNTIME_JS replays saved edits (also inside single HTML exports).
EDITOR_JS is the point-and-click editor shown during "Play Offline".
"""
from __future__ import annotations

import json


def control_tag_content(ops: list[dict]) -> str:
    data = json.dumps(ops, ensure_ascii=False).replace("<", "\\u003c")
    return f"window.__replicator_edits={data};\n{CONTROL_RUNTIME_JS}"


CONTROL_RUNTIME_JS = r"""
(function () {
  if (window.__replicator_control) return;
  let ops = window.__replicator_edits || [];
  const page = () => window.__replicator_page || location.pathname;
  const current = () => ops.filter(o => !o.page || o.page === page());
  const pick = sel => { try { return document.querySelector(sel); } catch (_) { return null; } };
  const html = new WeakMap();

  function setText(el, value) {
    const nodes = [...el.childNodes].filter(n => n.nodeType === 3 && n.nodeValue.trim());
    if (el.children.length && nodes.length) {
      if (nodes[0].nodeValue !== value) nodes[0].nodeValue = value;
    } else if (el.textContent !== value) el.textContent = value;
  }
  function setStyle(el, prop, value) {
    if (value === '' || value == null) el.style.removeProperty(prop);
    else if (el.style.getPropertyValue(prop) !== value || el.style.getPropertyPriority(prop) !== 'important')
      el.style.setProperty(prop, value, 'important');
  }
  function addNode(o, target) {
    if (document.querySelector('[data-rep-op="' + o.id + '"]')) return;
    let node;
    if (o.kind === 'clone') {
      node = target.cloneNode(true);
      node.removeAttribute('id');
      node.querySelectorAll('[data-rep-op]').forEach(n => n.removeAttribute('data-rep-op'));
    } else {
      const t = document.createElement('template');
      t.innerHTML = o.value;
      node = t.content.firstElementChild;
    }
    if (!node) return;
    node.setAttribute('data-rep-op', o.id);
    target.insertAdjacentElement('afterend', node);
  }
  // ------------------------------------------------------------ site-wide colors and fonts
  const paint = document.createElement('canvas').getContext('2d'), parsed = new Map(), siteDone = new WeakMap(), sheetSeen = new WeakMap();
  const COLOR_RE = /#[0-9a-f]{3,8}\b|rgba?\([^)]*\)|hsla?\([^)]*\)|\b(?:white|black)\b/gi;
  function parseColor(value) {
    if (parsed.has(value)) return parsed.get(value);
    paint.fillStyle = '#010203'; paint.fillStyle = value; const a = paint.fillStyle;
    paint.fillStyle = '#040506'; paint.fillStyle = value; const b = paint.fillStyle;
    let out = null;
    if (a === b) {
      const m = /rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)/.exec(a);
      out = m ? {hex: '#' + [m[1], m[2], m[3]].map(v => (+v).toString(16).padStart(2, '0')).join(''), a: m[4] === undefined ? 1 : +m[4]}
              : {hex: a, a: 1};
    }
    parsed.set(value, out);
    return out;
  }
  function withAlpha(hex, a) {
    if (a >= 1) return hex;
    const n = parseInt(hex.slice(1), 16);
    return 'rgba(' + (n >> 16) + ', ' + ((n >> 8) & 255) + ', ' + (n & 255) + ', ' + a + ')';
  }
  function swapValue(value, prop, o) {
    if (o.kind === 'recolor') {
      if (!/color|background|border|outline|fill|stroke|shadow|gradient|^--/.test(prop)) return value;
      return value.replace(COLOR_RE, t => { const c = parseColor(t); return c && c.hex === o.from ? withAlpha(o.to, c.a) : t; });
    }
    if (prop !== 'font-family' && !prop.startsWith('--')) return value;
    const name = o.from.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    return value.replace(new RegExp('(^|,)(\\s*)(["\']?)' + name + '\\3(?=\\s*(?:,|$))', 'gi'), (_m, a, b) => a + b + '"' + o.to + '"');
  }
  function fixStyle(style, list) {
    let seen = siteDone.get(style);
    if (!seen) siteDone.set(style, seen = new Set());
    const todo = list.filter(o => !seen.has(o.id));
    if (!todo.length) return;
    for (let i = style.length - 1; i >= 0; i--) {
      const p = style[i], old = style.getPropertyValue(p);
      let v = old;
      for (const o of todo) v = swapValue(v, p, o);
      if (v !== old) style.setProperty(p, v, style.getPropertyPriority(p));
    }
    todo.forEach(o => seen.add(o.id));
  }
  function fixRules(rules, list) {
    for (const r of rules) {
      if (r.style) fixStyle(r.style, list);
      if (r.cssRules) fixRules(r.cssRules, list);
    }
  }
  let siteTimer = 0;
  function runSite() {
    siteTimer = 0;
    const list = current().filter(o => o.kind === 'recolor' || o.kind === 'font');
    if (!list.length) return;
    const faces = list.filter(o => o.kind === 'font' && o.src).map(o => '@font-face{font-family:"' + o.to + '";src:url("' + o.src + '");font-display:swap}').join('\n');
    let face = document.getElementById('__replicator_fonts');
    if (faces && !face) { face = document.createElement('style'); face.id = '__replicator_fonts'; document.documentElement.append(face); }
    if (face && face.textContent !== faces) face.textContent = faces;
    const stamp = list.map(o => o.id).join();
    for (const sheet of document.styleSheets) {
      const owner = sheet.ownerNode;
      if (owner && owner.id && owner.id.startsWith('__replicator')) continue;
      try {
        const mark = sheet.cssRules.length + '|' + stamp;
        if (sheetSeen.get(sheet) !== mark) { fixRules(sheet.cssRules, list); sheetSeen.set(sheet, mark); }
      } catch (_) { sheetSeen.delete(sheet); }
    }
    document.querySelectorAll('[style]').forEach(el => fixStyle(el.style, list));
    const colors = new Map(list.filter(o => o.kind === 'recolor').map(o => [o.from, o.to]));
    if (!colors.size || !document.body) return;
    let left = 4000;
    for (const el of document.querySelectorAll('body, body *')) {
      if (--left < 0) break;
      const cs = getComputedStyle(el);
      for (const p of ['color', 'background-color', 'border-top-color', 'fill', 'stroke']) {
        const c = parseColor(cs.getPropertyValue(p));
        if (c && c.a > 0 && colors.has(c.hex) && (p !== 'border-top-color' || parseFloat(cs.borderTopWidth) > 0))
          el.style.setProperty(p, withAlpha(colors.get(c.hex), c.a), 'important');
      }
    }
  }
  function setMeta(name, value) {
    let m = document.head && document.head.querySelector('meta[name="' + name + '"]');
    if (!m && document.head) { m = document.createElement('meta'); m.name = name; document.head.append(m); }
    if (m && m.content !== value) m.content = value;
  }
  function setIcon(href) {
    if (!document.head) return;
    const all = [...document.head.querySelectorAll('link[rel~="icon"]')];
    if (!all.length) { const l = document.createElement('link'); l.rel = 'icon'; document.head.append(l); all.push(l); }
    all.forEach(l => { if (l.getAttribute('href') !== href) l.setAttribute('href', href); });
  }
  function applyDom() {
    if (!siteTimer && current().some(o => o.kind === 'recolor' || o.kind === 'font')) siteTimer = setTimeout(runSite, 120);
    for (const o of current()) {
      if (o.kind === '3d' || o.kind === 'recolor' || o.kind === 'font') continue;
      if (o.kind === 'meta') { setMeta(o.name, o.value); continue; }
      if (o.kind === 'favicon') { setIcon(o.value); continue; }
      if (o.kind === 'title') { if (document.title !== o.value) document.title = o.value; continue; }
      const el = pick(o.sel);
      if (!el) continue;
      if (o.kind === 'style') for (const p of Object.keys(o.value)) setStyle(el, p, o.value[p]);
      else if (o.kind === 'text') setText(el, o.value);
      else if (o.kind === 'remove') setStyle(el, 'display', 'none');
      else if (o.kind === 'move') setStyle(el, 'translate', o.value.x + 'px ' + o.value.y + 'px');
      else if (o.kind === 'attr') {
        if (el.getAttribute(o.name) !== o.value) el.setAttribute(o.name, o.value);
        if (o.name === 'src' && el.hasAttribute('srcset')) el.removeAttribute('srcset');
      } else if (o.kind === 'html') {
        if (html.get(el) !== el.innerHTML) { el.innerHTML = o.value; html.set(el, el.innerHTML); }
      } else if (o.kind === 'clone' || o.kind === 'insert') addNode(o, el);
    }
  }
  let queued = false;
  function schedule() {
    if (queued) return;
    queued = true;
    setTimeout(() => { queued = false; applyDom(); }, 60);
  }
  function watch() {
    new MutationObserver(schedule).observe(document, {subtree: true, childList: true, characterData: true});
    document.addEventListener('DOMContentLoaded', applyDom);
    addEventListener('load', schedule);
    if (document.readyState !== 'loading') applyDom();
  }

  // ------------------------------------------------------------ Three.js scenes
  const scenes = [], cache = new Map(), views = new Map(), images = new Map();
  let camera = null, liveOp = null, lastTarget = null;
  function wrapRenderer(r) {
    if (r.__replicatorWrapped) return;
    r.__replicatorWrapped = true;
    const render = r.render;
    r.render = function (scene, cam) {
      if (scene && scene.isScene && !scenes.includes(scene)) scenes.push(scene);
      if (cam && cam.isPerspectiveCamera && (!camera || scene === scenes[0])) camera = cam;
      if (scene && scene.isScene && cam) views.set(scene, {camera: cam, renderer: this, at: performance.now()});
      const target = this.getRenderTarget && this.getRenderTarget();
      if (target && target.texture) lastTarget = target.texture;
      apply3d();
      return render.apply(this, arguments);
    };
  }
  if (!window.__THREE_DEVTOOLS__) {
    const tools = new EventTarget();
    tools.addEventListener('observe', e => { if (e.detail && e.detail.isWebGLRenderer) wrapRenderer(e.detail); });
    window.__THREE_DEVTOOLS__ = tools;
  }
  const safeName = name => String(name).replace(/\//g, '\u2215');
  function childKey(parent, child) {
    if (!child.name) return 'i:' + parent.children.indexOf(child);
    const same = parent.children.filter(c => c.name === child.name);
    return 'n:' + safeName(child.name) + ':' + same.indexOf(child);
  }
  function resolve(path) {
    if (path === 'camera') return camera;
    const parts = path.split('/');
    let node = scenes[+parts[0]];
    for (const key of parts.slice(1)) {
      if (!node) return null;
      const m = /^n:(.*):(\d+)$/.exec(key);
      node = m ? node.children.filter(c => c.name && safeName(c.name) === m[1])[+m[2]] : node.children[+key.slice(2)];
    }
    return node || null;
  }
  function pathOf(node) {
    if (node === camera) return 'camera';
    const parts = [];
    for (; node.parent; node = node.parent) parts.unshift(childKey(node.parent, node));
    const i = scenes.indexOf(node);
    return i < 0 ? null : [i, ...parts].join('/');
  }
  const materials = o => !o.material ? [] : Array.isArray(o.material) ? o.material : [o.material];
  const SLOTS = ['map', 'emissiveMap', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'alphaMap', 'bumpMap', 'lightMap'];
  const slotTexture = (m, slot) => slot.startsWith('u:') ? (m.uniforms && m.uniforms[slot.slice(2)] || {}).value : m[slot];
  function slotsOf(m) {
    const out = SLOTS.filter(s => m[s] && m[s].isTexture);
    for (const k of Object.keys(m.uniforms || {})) {
      const v = m.uniforms[k] && m.uniforms[k].value;
      if (v && v.isTexture) out.push('u:' + k);
    }
    return out;
  }
  const drawable = i => !!i && ((window.HTMLImageElement && i instanceof HTMLImageElement) ||
    (window.HTMLCanvasElement && i instanceof HTMLCanvasElement) ||
    (window.ImageBitmap && i instanceof ImageBitmap) || (window.OffscreenCanvas && i instanceof OffscreenCanvas));
  const canSwap = t => !!t && t.isTexture && !t.isCompressedTexture && !t.isDataTexture && !t.isCubeTexture &&
    !t.isVideoTexture && !t.isRenderTargetTexture && !t.isDepthTexture && drawable(t.image);
  function setTexture(m, slot, url) {
    const tex = slotTexture(m, slot);
    if (!canSwap(tex) || tex.__replicatorSrc === url) return;
    let img = images.get(url);
    if (!img) { img = new Image(); img.src = url; images.set(url, img); }
    if (!img.complete || !img.naturalWidth) return;
    tex.__replicatorSrc = url;
    tex.image = img;
    tex.needsUpdate = true;
  }
  function setUniform(u, value) {
    if (!u) return;
    const now = u.value;
    if (typeof now === 'number') u.value = +value;
    else if (now && now.isColor) now.set(value);
    else if (now && now.fromArray && Array.isArray(value)) now.fromArray(value);
  }
  // ------------------------------------------------------------ show an image or text on any 3D object
  const ownerOf = (o, key) => {
    for (let p = o && Object.getPrototypeOf(o); p; p = Object.getPrototypeOf(p))
      if (Object.prototype.hasOwnProperty.call(p, key)) return p.constructor;
    return null;
  };
  function threeClasses() {  // Three.js is bundled away, so its classes are found through live objects
    const out = {Texture: ownerOf(lastTarget, 'transformUv')};
    const walk = n => {
      if (n.isMesh && !out.Mesh) out.Mesh = ownerOf(n, 'updateMorphTargets');
      const g = n.geometry;
      if (g && !out.Geometry) out.Geometry = ownerOf(g, 'setAttribute');
      const a = g && g.attributes && g.attributes.position;
      if (a && !a.isInterleavedBufferAttribute && !out.Attribute) out.Attribute = ownerOf(a, 'setXYZ');
      for (const m of materials(n)) for (const s of slotsOf(m)) {
        const t = slotTexture(m, s);
        if (t && !out.Texture) out.Texture = ownerOf(t, 'transformUv');
      }
      (n.children || []).forEach(walk);
    };
    scenes.forEach(walk);
    return out;
  }
  const SKIN_F = ['uniform sampler2D uRepMap;', 'uniform float uRepOpacity;', 'varying vec2 vRepUv;', 'void main() {',
    '  vec4 c = texture2D(uRepMap, vRepUv);', '  if (c.a < 0.01) discard;', '  gl_FragColor = vec4(c.rgb, c.a * uRepOpacity);', '}'].join('\n');
  const SKIN_V = ['varying vec2 vRepUv;', 'void main() {', '  vRepUv = uv;', '  vec4 p = vec4(position, 1.0);',
    '#ifdef USE_INSTANCING', '  p = instanceMatrix * p;', '#endif', '  gl_Position = projectionMatrix * modelViewMatrix * p;', '}'].join('\n');
  const SKIN_RAW = ['precision highp float;', 'attribute vec3 position;', 'attribute vec2 uv;', 'uniform mat4 modelViewMatrix;',
    'uniform mat4 projectionMatrix;', SKIN_V].join('\n');
  function injectUv(src) {
    const i = src.lastIndexOf('}');
    return 'varying vec2 vRepUv;\n' + src.slice(0, i) + '  vRepUv = uv;\n' + src.slice(i);
  }
  function skinMaterial(base, tex, plain, shared) {
    const m = base.clone();
    if (m.isShaderMaterial) {
      const raw = m.isRawShaderMaterial;
      m.uniforms = {...m.uniforms, ...shared};
      m.vertexShader = raw ? SKIN_RAW : plain || m.glslVersion ? SKIN_V : injectUv(m.vertexShader);
      m.fragmentShader = (raw ? 'precision highp float;\n' : '') + SKIN_F;
      m.glslVersion = null;
    } else {
      m.onBeforeCompile = s => {
        Object.assign(s.uniforms, shared);
        s.vertexShader = plain ? SKIN_V : injectUv(s.vertexShader);
        s.fragmentShader = SKIN_F;
      };
      m.customProgramCacheKey = () => 'replicator-skin-' + plain;
    }
    Object.assign(m, {transparent: true, opacity: 1, alphaTest: 0, side: 2, wireframe: false, visible: true,
                      colorWrite: true, toneMapped: false, needsUpdate: true});
    return m;
  }
  function paintSkin(sp) {
    let img = null;
    if (sp.type === 'image') {
      img = images.get(sp.src);
      if (!img) { img = new Image(); img.src = sp.src; images.set(sp.src, img); }
      if (!img.complete || !img.naturalWidth) return null;
    }
    const W = sp.aspect >= 1 ? 1024 : Math.max(64, Math.round(1024 * sp.aspect));
    const H = sp.aspect >= 1 ? Math.max(64, Math.round(1024 / sp.aspect)) : 1024;
    const c = document.createElement('canvas');
    c.width = W; c.height = H;
    const x = c.getContext('2d');
    if (sp.bg) { x.fillStyle = sp.bg; x.fillRect(0, 0, W, H); }
    if (img) {
      const k = Math.min(W / img.naturalWidth, H / img.naturalHeight), w = img.naturalWidth * k, h = img.naturalHeight * k;
      x.drawImage(img, (W - w) / 2, (H - h) / 2, w, h);
      return c;
    }
    const N = (window.__replicator_text || {}).nativeCanvas || x;
    const lines = String(sp.text || '').split('\n'), family = getComputedStyle(document.body).fontFamily || 'sans-serif';
    x.font = '700 100px ' + family;
    const widest = Math.max(1, ...lines.map(l => N.measureText.call(x, l).width));
    const size = Math.max(8, Math.min(100 * W * 0.92 / widest, H * 0.86 / lines.length / 1.15));
    x.font = '700 ' + size + 'px ' + family;
    x.fillStyle = sp.color || '#ffffff';
    x.textAlign = 'center';
    x.textBaseline = 'middle';
    lines.forEach((l, i) => N.fillText.call(x, l, W / 2, H / 2 + (i - (lines.length - 1) / 2) * size * 1.15));
    return c;
  }
  function firstMaterial(node) {
    let found = null;
    const walk = n => { if (!found) found = materials(n)[0] || null; if (!found) (n.children || []).forEach(walk); };
    walk(node);
    if (!found) scenes.forEach(walk);
    return found;
  }
  function buildSkin(node, s) {
    const sp = s.spec, canvas = paintSkin(sp);
    if (!canvas) return;
    const k = threeClasses(), base = firstMaterial(node);
    if (!k.Texture || !base) { s.failed = true; return; }
    const tex = new k.Texture(canvas);
    const old = materials(node).map(m => slotsOf(m).map(x => slotTexture(m, x))[0]).find(Boolean);
    tex.flipY = sp.mode === 'surface' && old ? old.flipY : true;
    tex.needsUpdate = true;
    s.shared = {uRepMap: {value: tex}, uRepOpacity: {value: 1}};
    if (sp.mode === 'surface') {
      const made = materials(node).map(m => skinMaterial(m, tex, false, s.shared));
      s.material = Array.isArray(node.material) ? made : made[0];
    } else {
      if (!k.Mesh || !k.Geometry || !k.Attribute || !node.parent) { s.failed = true; return; }
      const {min, max, axes: [a, b, c], flipU} = sp, mid = (min[c] + max[c]) / 2, pos = [], uv = [];
      for (const [i, j] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
        const p = [];
        p[a] = i ? max[a] : min[a]; p[b] = j ? max[b] : min[b]; p[c] = mid;
        pos.push(...p);
        uv.push(flipU ? 1 - i : i, j);
      }
      const g = new k.Geometry();
      g.setAttribute('position', new k.Attribute(new Float32Array(pos), 3));
      g.setAttribute('uv', new k.Attribute(new Float32Array(uv), 2));
      g.setIndex([0, 1, 2, 2, 1, 3]);
      s.plane = new k.Mesh(g, skinMaterial(base, tex, true, s.shared));
      s.plane.name = '__replicator_replacement';
      s.plane.frustumCulled = false;
      s.plane.renderOrder = node.renderOrder || 0;
      s.plane.__repOwner = node;
      node.parent.add(s.plane);
    }
    s.ready = true;
  }
  const sameSkin = (a, b) => Object.keys({...a, ...b}).every(k => JSON.stringify(a[k]) === JSON.stringify(b[k]));
  function applySkin(node, v) {
    let s = node.__repSkin;
    if (s && s.spec !== v.skin) {
      if (sameSkin(s.spec, v.skin)) s.spec = v.skin;
      else {
        if (s.plane && s.plane.parent) s.plane.parent.remove(s.plane);
        if (s.original) node.material = s.original;
        s = null;
      }
    }
    if (!s) s = node.__repSkin = {spec: v.skin};
    if (s.failed) return;
    if (!s.ready) {
      try { buildSkin(node, s); } catch (err) { s.failed = true; console.warn('Replicator:', err); }
      if (!s.ready) return;
    }
    s.shared.uRepOpacity.value = v.opacity === undefined ? 1 : v.opacity;
    if (s.plane) {
      s.plane.position.copy(node.position);
      s.plane.quaternion.copy(node.quaternion);
      s.plane.scale.copy(node.scale);
      s.plane.visible = v.visible !== false;
      node.visible = false;
    } else if (node.material !== s.material) {
      s.original = node.material;
      node.material = s.material;
    }
  }
  const shown = n => n.__repSkin && n.__repSkin.plane ? n.__repSkin.plane.visible : n.visible !== false;
  function skinState(path) {
    const n = resolve(path), s = n && n.__repSkin;
    return !s ? null : s.failed ? 'failed' : s.ready ? 'ok' : 'wait';
  }
  function apply3d() {
    for (const o of liveOp ? ops.concat(liveOp) : ops) {
      if (o.kind !== '3d' || (o.page && o.page !== page())) continue;
      let node = cache.get(o.path);
      if (!node || (o.path !== 'camera' && !node.parent && !node.isScene)) {
        node = resolve(o.path);
        if (!node) continue;
        cache.set(o.path, node);
      }
      const v = o.value;
      if (v.visible !== undefined) node.visible = v.visible;
      if (v.position) node.position.set(...v.position);
      if (v.rotation) node.rotation.set(...v.rotation.map(d => d * Math.PI / 180));
      if (v.scale && node !== camera) node.scale.set(...v.scale);
      if (v.fov !== undefined && node.isCamera && node.fov !== v.fov) { node.fov = v.fov; node.updateProjectionMatrix(); }
      if (v.text !== undefined && typeof node.text === 'string' && node.text !== v.text) {
        node.text = v.text;
        if (node.sync) node.sync();
      }
      for (const m of materials(node)) {
        if (v.color) {
          if (m.color) m.color.set(v.color);
          else if (m.uniforms && m.uniforms.uColor && m.uniforms.uColor.value && m.uniforms.uColor.value.set)
            m.uniforms.uColor.value.set(v.color);
        }
        if (v.emissive && m.emissive) m.emissive.set(v.emissive);
        for (const k of ['roughness', 'metalness']) if (v[k] !== undefined && typeof m[k] === 'number') m[k] = v[k];
        if (v.opacity !== undefined && (m.opacity !== v.opacity || !m.transparent)) {
          m.opacity = v.opacity;
          if (!m.transparent) { m.transparent = true; m.needsUpdate = true; }
        }
        if (v.wireframe !== undefined) m.wireframe = v.wireframe;
        if (v.uniforms && m.uniforms) for (const k of Object.keys(v.uniforms)) setUniform(m.uniforms[k], v.uniforms[k]);
        if (v.textures) for (const k of Object.keys(v.textures)) setTexture(m, k, v.textures[k]);
      }
      if (v.skin) applySkin(node, v);
    }
  }
  function tree() {
    const out = [];
    const walk = (node, path, depth) => {
      if (out.length >= 6000) return;
      const said = typeof node.text === 'string' && node.text.trim() ? '"' + node.text.trim().slice(0, 40) + '"' : '';
      out.push({path, depth, label: node.name || said || node.type || 'Object', type: node.type || '',
                kids: (node.children || []).filter(c => !c.__repOwner).length, visible: shown(node)});
      for (const c of node.children || []) if (!c.__repOwner) walk(c, path + '/' + childKey(node, c), depth + 1);
    };
    scenes.forEach((s, i) => walk(s, String(i), 0));
    if (camera) out.unshift({path: 'camera', depth: 0, label: 'Camera', type: camera.type, kids: 0, visible: true});
    return out;
  }
  function read3d(path) {
    const n = resolve(path);
    if (!n) return null;
    const round = v => Math.round(v * 1000) / 1000, m = materials(n)[0];
    const hexOf = c => c && c.getHexString ? '#' + c.getHexString() : undefined;
    const color = m && (m.color || (m.uniforms && m.uniforms.uColor && m.uniforms.uColor.value));
    const uniforms = [];
    for (const k of Object.keys(m && m.uniforms || {}).slice(0, 60)) {
      const v = m.uniforms[k] && m.uniforms[k].value;
      if (typeof v === 'number') uniforms.push({name: k, type: 'number', value: round(v)});
      else if (v && v.isColor) uniforms.push({name: k, type: 'color', value: hexOf(v)});
      else if (v && v.toArray && v.fromArray && !v.isTexture && (v.isVector2 || v.isVector3 || v.isVector4))
        uniforms.push({name: k, type: 'vector', value: v.toArray().map(round)});
    }
    const pos = n.geometry && n.geometry.attributes && n.geometry.attributes.position;
    return {visible: shown(n), position: n.position.toArray().map(round),
            rotation: [n.rotation.x, n.rotation.y, n.rotation.z].map(r => round(r * 180 / Math.PI)),
            scale: n.scale.toArray().map(round), fov: n.isPerspectiveCamera ? n.fov : undefined,
            color: hexOf(color), emissive: m ? hexOf(m.emissive) : undefined,
            roughness: m && typeof m.roughness === 'number' ? round(m.roughness) : undefined,
            metalness: m && typeof m.metalness === 'number' ? round(m.metalness) : undefined,
            opacity: m ? m.opacity : undefined, wireframe: m ? !!m.wireframe : undefined,
            type: n.type || 'Object', material: m ? m.type : undefined, vertices: pos ? pos.count : undefined, uniforms};
  }
  function textures3d(path) {
    const n = resolve(path), out = [];
    if (!n) return out;
    for (const m of materials(n)) for (const slot of slotsOf(m)) {
      const t = slotTexture(m, slot);
      if (!out.some(x => x.slot === slot)) out.push({slot, image: drawable(t.image) ? t.image : null, swap: canSwap(t)});
    }
    return out;
  }
  function texts3d(path) {
    const n = resolve(path), T = window.__replicator_text, drawn = new Set();
    if (!n) return {own: null, drawn: []};
    for (const m of materials(n)) for (const slot of slotsOf(m)) {
      const img = (slotTexture(m, slot) || {}).image;
      if (T && T.canvasText && img) for (const s of T.canvasText(img)) drawn.add(s);
    }
    return {own: typeof n.text === 'string' ? n.text : null, drawn: [...drawn]};
  }
  function flash(path) {
    const n = resolve(path);
    if (!n) return;
    const was = n.visible;
    let left = 6;
    const t = setInterval(() => { n.visible = !n.visible; if (--left <= 0) { clearInterval(t); n.visible = was; } }, 130);
  }
  // Many sites hide the real pointer and draw their own, which stops moving under our tools.
  function showCursor(kind) {
    let s = document.getElementById('__replicator_cursor');
    if (!kind) { if (s) s.remove(); return; }
    if (!s) {
      s = document.createElement('style');
      s.id = '__replicator_cursor';
      document.documentElement.append(s);
    }
    s.textContent = ':root,:root *,:root *::before,:root *::after{cursor:' + kind + ' !important}';
  }
  // Smooth-scroll scripts cancel every wheel event. This runs first, so our panels keep theirs.
  for (const type of ['wheel', 'mousewheel', 'DOMMouseScroll', 'touchstart', 'touchmove'])
    addEventListener(type, e => {
      if (e.composedPath().some(n => n && (n.id === '__replicator_ui_host' || n.id === '__replicator_editor_host')))
        e.stopImmediatePropagation();
    }, {capture: true, passive: true});
  window.__replicator_control = {
    page, watch, showCursor, parseColor, applyNow: applyDom, tree, read3d, textures3d, texts3d, flash, resolve, pathOf, skinState,
    views: () => views,
    preview(op) { liveOp = op; },
    get ops() { return ops; },
    setOps(list) { ops = list; liveOp = null; cache.clear(); applyDom(); }
  };
  watch();
})();
"""


EDITOR_JS = r"""
(function () {
  if (window.__replicator_editor) return;
  const C = () => window.__replicator_control;
  const STORE = '__replicator_editor';
  let saved = {};
  try { saved = JSON.parse(sessionStorage.getItem(STORE) || '{}'); } catch (_) {}
  let past = saved.past || [], future = saved.future || [];
  let host, root, panel, body, list, search, hoverBox, selBox, tagBox, toastBox;
  let active = false, interact = false, tab = saved.tab || 'page', side = saved.side || 'right';
  let sel = null, hover = null, drag = null, dragEnded = 0, under = [], node3d = saved.node || null, filterText = '';
  let hover3d = null, hits3d = [], drag3d = null, reveal = !!saved.node;
  const open3d = new Set(), domOpen = new WeakSet();

  function remember(open) {
    try {
      sessionStorage.setItem(STORE, JSON.stringify({past: past.slice(-40), future: future.slice(-40), side, open, tab, node: node3d}));
    } catch (_) {}
  }
  function h(tag, props, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
      else if (k === 'class') n.className = v;
      else if (k in n && k !== 'list') n[k] = v;
      else n.setAttribute(k, v);
    }
    for (const c of kids.flat()) if (c != null) n.append(c);
    return n;
  }
  function toast(msg, bad) {
    toastBox.textContent = msg;
    toastBox.style.background = bad ? '#ff6b5e' : '#c6f135';
    toastBox.style.display = 'block';
    clearTimeout(toast.t);
    toast.t = setTimeout(() => { toastBox.style.display = 'none'; }, 2200);
  }
  async function persist() {
    remember(active);
    try {
      const r = await fetch('/__replicator/edits', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                    body: JSON.stringify({ops: C().ops})});
      if (!r.ok) throw new Error('Could not save');
    } catch (err) { toast(err.message, true); }
  }
  const newId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
  function commit(op, sameAs) {
    past.push(C().ops);
    future = [];
    const next = C().ops.filter(o => !(sameAs && sameAs(o)));
    next.push({id: newId(), page: C().page(), ...op});
    C().setOps(next);
    persist();
    return next[next.length - 1];
  }
  async function jump(from, to) {
    if (!from.length) return toast('Nothing to change');
    to.push(C().ops);
    C().setOps(from.pop());
    await persist();
    location.reload();
  }

  function selector(el) {
    if (el === document.body) return 'body';
    if (el === document.documentElement) return 'html';
    if (el.dataset && el.dataset.repOp) return '[data-rep-op="' + el.dataset.repOp + '"]';
    const parts = [];
    for (let n = el; n && n !== document.body && n.nodeType === 1; n = n.parentElement) {
      if (n.dataset.repOp) { parts.unshift('[data-rep-op="' + n.dataset.repOp + '"]'); return parts.join(' > '); }
      if (n.id && document.querySelectorAll('#' + CSS.escape(n.id)).length === 1) {
        parts.unshift('#' + CSS.escape(n.id));
        return parts.join(' > ');
      }
      const tag = CSS.escape(n.localName);
      const same = n.parentElement ? [...n.parentElement.children].filter(c => c.localName === n.localName) : [n];
      parts.unshift(tag + ':nth-of-type(' + (same.indexOf(n) + 1) + ')');
    }
    return 'body > ' + parts.join(' > ');
  }
  const label = el => el.localName + (el.id ? '#' + el.id : el.classList.length ? '.' + el.classList[0] : '');
  const isUi = t => t === host || (t && t.id === '__replicator_ui_host');
  const pointTarget = (x, y) => { const t = document.elementFromPoint(x, y); return isUi(t) ? null : t; };
  function hex(value) {
    const m = /rgba?\((\d+)[, ]+(\d+)[, ]+(\d+)/.exec(value || '');
    return m ? '#' + [m[1], m[2], m[3]].map(v => (+v).toString(16).padStart(2, '0')).join('') : '#000000';
  }
  function placeRect(box, r) {
    if (!r) { box.style.display = 'none'; return; }
    Object.assign(box.style, {display: 'block', left: r.left + 'px', top: r.top + 'px',
                              width: r.width + 'px', height: r.height + 'px'});
  }
  const rectOf = el => el && el.isConnected ? el.getBoundingClientRect() : null;
  function placeTag(r, text) {
    if (!r) { tagBox.style.display = 'none'; return; }
    tagBox.textContent = text + '  ' + Math.round(r.width) + ' × ' + Math.round(r.height);
    Object.assign(tagBox.style, {display: 'block', left: Math.max(4, r.left) + 'px',
                                 top: (r.top > 24 ? r.top - 22 : r.top + 3) + 'px'});
  }
  function tick() {
    if (!active) return;
    const c = C(), picked = node3d ? c.resolve(node3d) : null;
    placeRect(selBox, interact ? null : picked ? rect3d(picked) : rectOf(sel));
    let r = null, text = '';
    if (!interact && !drag && !drag3d) {
      if (hover3d && hover3d !== picked) { r = rect3d(hover3d); text = name3d(hover3d); }
      else if (!hover3d && hover && hover !== sel) { r = rectOf(hover); text = label(hover); }
    }
    placeRect(hoverBox, r);
    placeTag(r, text);
    requestAnimationFrame(tick);
  }

  // ------------------------------------------------------------ finding 3D objects under the mouse
  function inv(e) {
    const [a,b,c,d,f,g,h,i,j,k,l,m,n,o,p,q] = e;
    const s0=a*g-b*f, s1=a*h-c*f, s2=a*i-d*f, s3=b*h-c*g, s4=b*i-d*g, s5=c*i-d*h;
    const t0=j*o-k*n, t1=j*p-l*n, t2=j*q-m*n, t3=k*p-l*o, t4=k*q-m*o, t5=l*q-m*p;
    let det = s0*t5 - s1*t4 + s2*t3 + s3*t2 - s4*t1 + s5*t0;
    if (!det) return null;
    det = 1 / det;
    return [(g*t5-h*t4+i*t3)*det, (c*t4-b*t5-d*t3)*det, (o*s5-p*s4+q*s3)*det, (l*s4-k*s5-m*s3)*det,
            (h*t2-f*t5-i*t1)*det, (a*t5-c*t2+d*t1)*det, (p*s2-n*s5-q*s1)*det, (j*s5-l*s2+m*s1)*det,
            (f*t4-g*t2+i*t0)*det, (b*t2-a*t4-d*t0)*det, (n*s4-o*s2+q*s0)*det, (k*s2-j*s4-m*s0)*det,
            (g*t1-f*t3-h*t0)*det, (a*t3-b*t1+c*t0)*det, (o*s1-n*s3-p*s0)*det, (j*s3-k*s1+l*s0)*det];
  }
  function times(a, b) {
    const r = new Array(16);
    for (let c = 0; c < 4; c++) for (let w = 0; w < 4; w++)
      r[c*4+w] = a[w]*b[c*4] + a[w+4]*b[c*4+1] + a[w+8]*b[c*4+2] + a[w+12]*b[c*4+3];
    return r;
  }
  function pt(m, x, y, z) {
    const w = m[3]*x + m[7]*y + m[11]*z + m[15] || 1;
    return [(m[0]*x+m[4]*y+m[8]*z+m[12])/w, (m[1]*x+m[5]*y+m[9]*z+m[13])/w, (m[2]*x+m[6]*y+m[10]*z+m[14])/w];
  }
  const dirOf = (m, x, y, z) => [m[0]*x+m[4]*y+m[8]*z, m[1]*x+m[5]*y+m[9]*z, m[2]*x+m[6]*y+m[10]*z];
  const dot = (a, b) => a[0]*b[0] + a[1]*b[1] + a[2]*b[2];
  const posCache = new WeakMap(), boundCache = new WeakMap();
  function positions(g) {
    const p = g.attributes && g.attributes.position;
    if (!p) return null;
    if (p.array instanceof Float32Array && !p.isInterleavedBufferAttribute && p.itemSize === 3 && !p.normalized) return p.array;
    let c = posCache.get(p);
    if (c && c.length === p.count * 3) return c;
    c = new Float32Array(p.count * 3);
    for (let i = 0; i < p.count; i++) { c[i*3] = p.getX(i); c[i*3+1] = p.getY(i); c[i*3+2] = p.getZ(i); }
    posCache.set(p, c);
    return c;
  }
  function bounds(g) {
    let b = boundCache.get(g);
    if (b) return b;
    let min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
    if (g.boundingBox && isFinite(g.boundingBox.min.x)) { min = g.boundingBox.min.toArray(); max = g.boundingBox.max.toArray(); }
    else {
      const a = positions(g);
      if (!a) return null;
      for (let i = 0; i < a.length; i += 3) for (let k = 0; k < 3; k++) {
        if (a[i+k] < min[k]) min[k] = a[i+k];
        if (a[i+k] > max[k]) max[k] = a[i+k];
      }
    }
    if (!isFinite(min[0] + max[0] + min[1] + max[1] + min[2] + max[2])) return null;
    const c = [0, 1, 2].map(k => (min[k] + max[k]) / 2);
    const r = Math.hypot(max[0]-c[0], max[1]-c[1], max[2]-c[2]);
    b = {min, max, c, r};
    if (!g.isInstancedBufferGeometry) boundCache.set(g, b);  // instanced text changes its box
    return b;
  }
  function hitSphere(o, d, b) {
    const f = [o[0]-b.c[0], o[1]-b.c[1], o[2]-b.c[2]], A = dot(d, d), B = dot(f, d), D = B*B - A*(dot(f, f) - b.r*b.r);
    if (D < 0 || !A) return null;
    const far = (-B + Math.sqrt(D)) / A;
    return far < 0 ? null : Math.max(0, (-B - Math.sqrt(D)) / A);
  }
  function hitBox(o, d, b) {
    let lo = 0, hi = Infinity;
    for (let k = 0; k < 3; k++) {
      if (Math.abs(d[k]) < 1e-12) { if (o[k] < b.min[k] || o[k] > b.max[k]) return null; continue; }
      let p = (b.min[k]-o[k])/d[k], q = (b.max[k]-o[k])/d[k];
      if (p > q) [p, q] = [q, p];
      lo = Math.max(lo, p); hi = Math.min(hi, q);
      if (lo > hi) return null;
    }
    return lo;
  }
  function hitTriangles(g, o, d) {
    const a = positions(g), idx = g.index && g.index.array;
    const total = idx ? idx.length : a.length / 3, dr = g.drawRange || {start: 0, count: Infinity};
    const start = dr.start, end = Math.min(total, start + dr.count);
    let best = null;
    for (let n = start; n + 2 < end; n += 3) {
      const i = (idx ? idx[n] : n) * 3, j = (idx ? idx[n+1] : n+1) * 3, k = (idx ? idx[n+2] : n+2) * 3;
      const ex = a[j]-a[i], ey = a[j+1]-a[i+1], ez = a[j+2]-a[i+2], fx = a[k]-a[i], fy = a[k+1]-a[i+1], fz = a[k+2]-a[i+2];
      const px = d[1]*fz-d[2]*fy, py = d[2]*fx-d[0]*fz, pz = d[0]*fy-d[1]*fx, det = ex*px+ey*py+ez*pz;
      if (Math.abs(det) < 1e-14) continue;
      const tx = o[0]-a[i], ty = o[1]-a[i+1], tz = o[2]-a[i+2], u = (tx*px+ty*py+tz*pz)/det;
      if (u < 0 || u > 1) continue;
      const qx = ty*ez-tz*ey, qy = tz*ex-tx*ez, qz = tx*ey-ty*ex, v = (d[0]*qx+d[1]*qy+d[2]*qz)/det;
      if (v < 0 || u + v > 1) continue;
      const t = (fx*qx+fy*qy+fz*qz)/det;
      if (t >= 0 && (best === null || t < best)) best = t;
    }
    return best;
  }
  function worldMatrices(obj, limit) {
    const mw = obj.matrixWorld.elements;
    if (!obj.isInstancedMesh) return [mw];
    const out = [], a = obj.instanceMatrix.array, n = Math.min(obj.count, limit);
    for (let i = 0; i < n; i++) out.push(times(mw, a.subarray(i*16, i*16+16)));
    return out;
  }
  const sceneOf = obj => { while (obj.parent) obj = obj.parent; return obj; };
  const viewOf = obj => C().views().get(sceneOf(obj));
  function makeRay(view, x, y) {
    const r = view.renderer.domElement.getBoundingClientRect(), cam = view.camera;
    if (!r.width || x < r.left || x > r.right || y < r.top || y > r.bottom) return null;
    const nx = (x - r.left) / r.width * 2 - 1, ny = 1 - (y - r.top) / r.height * 2;
    const pi = cam.projectionMatrixInverse ? cam.projectionMatrixInverse.elements : inv(cam.projectionMatrix.elements);
    const w = cam.matrixWorld.elements, o = pt(w, ...pt(pi, nx, ny, -1)), f = pt(w, ...pt(pi, nx, ny, 0.9));
    return {o, d: [f[0]-o[0], f[1]-o[1], f[2]-o[2]]};
  }
  function rect3d(obj) {
    const view = viewOf(obj);
    if (!view || obj.isCamera) return null;
    const cam = view.camera, vm = cam.matrixWorldInverse.elements, pm = cam.projectionMatrix.elements;
    const box = view.renderer.domElement.getBoundingClientRect();
    let l = Infinity, t = Infinity, r = -Infinity, b = -Infinity, used = 0;
    const add = (x, y, z, m) => {
      const v = pt(vm, ...pt(m, x, y, z));
      if (cam.isPerspectiveCamera && v[2] >= 0) return;
      const n = pt(pm, ...v), sx = box.left + (n[0]+1)/2*box.width, sy = box.top + (1-n[1])/2*box.height;
      l = Math.min(l, sx); r = Math.max(r, sx); t = Math.min(t, sy); b = Math.max(b, sy);
    };
    const walk = o => {
      if (o.__repSkin && o.__repSkin.plane) o = o.__repSkin.plane;
      if (o.visible === false || used >= 300) return;
      const g = o.geometry, q = g && bounds(g);
      if (q) {
        used++;
        for (const m of worldMatrices(o, 64)) for (let c = 0; c < 8; c++)
          add(c&1 ? q.max[0] : q.min[0], c&2 ? q.max[1] : q.min[1], c&4 ? q.max[2] : q.min[2], m);
      }
      (o.children || []).forEach(walk);
    };
    walk(obj);
    if (!used) add(0, 0, 0, obj.matrixWorld.elements);
    if (l === Infinity) return null;
    if (r - l < 12) { l -= 6; r += 6; }
    if (b - t < 12) { t -= 6; b += 6; }
    l = Math.max(l, box.left); t = Math.max(t, box.top); r = Math.min(r, box.right); b = Math.min(b, box.bottom);
    return r > l && b > t ? {left: l, top: t, width: r-l, height: b-t} : null;
  }
  function testObject(obj, ray, view, hits, st) {
    const mats = obj.material ? (Array.isArray(obj.material) ? obj.material : [obj.material]) : [];
    if (mats.length && mats.every(m => m.visible === false || m.colorWrite === false || (m.transparent && m.opacity <= 0.01))) return;
    const g = obj.geometry, b = g && bounds(g);
    if (!b) return;
    let best = null, soft = false;
    for (const m of worldMatrices(obj, 3000)) {
      const im = inv(m);
      if (!im) continue;
      const o = pt(im, ...ray.o), d = dirOf(im, ...ray.d), near = hitSphere(o, d, b);
      if (near === null) continue;
      let t = near, loose = false;
      if (obj.isMesh && g.isInstancedBufferGeometry) { t = hitBox(o, d, b); loose = typeof obj.text !== 'string'; }
      else if (obj.isMesh && !obj.isSkinnedMesh && !(g.morphAttributes && g.morphAttributes.position)) {
        const count = (g.index ? g.index.count : g.attributes.position.count) / 3;
        if (st.budget >= count) { st.budget -= count; t = hitTriangles(g, o, d); } else loose = true;
      } else if (!obj.isSprite) loose = true;
      if (t !== null && (best === null || t < best)) { best = t; soft = loose; }
    }
    if (best === null) return;
    const verts = g.attributes.position ? g.attributes.position.count : 0;
    if (verts && verts <= 6 && typeof obj.text !== 'string') {  // full-screen effects should not win a click
      const r = rect3d(obj), c = view.renderer.domElement.getBoundingClientRect(), custom = mats[0] && mats[0].isShaderMaterial;
      const share = r ? r.width * r.height / (c.width * c.height) : 0;
      if (share >= 0.9 || (custom && share >= 0.4) || (custom && obj.frustumCulled === false)) soft = true;
    }
    hits.push({obj: obj.__repOwner || obj, t: best, soft});
  }
  function pick3d(x, y, stack) {
    const c = C(), hits = [], st = {budget: 3e6, seen: 0};
    if (!c.views().size) return hits;
    const all = [...c.views()], latest = Math.max(...all.map(v => v[1].at));
    for (const [scene, view] of all) {
      if (view.at < latest - 1500 || !stack.includes(view.renderer.domElement)) continue;
      const ray = makeRay(view, x, y);
      if (!ray) continue;
      const walk = n => {
        if (n.visible === false || st.seen++ > 30000) return;
        if ((n.isMesh || n.isSprite || n.isPoints || n.isLine) && (!n.layers || !view.camera.layers || n.layers.test(view.camera.layers)))
          testObject(n, ray, view, hits, st);
        (n.children || []).forEach(walk);
      };
      walk(scene);
    }
    return hits.sort((a, b) => a.soft - b.soft || a.t - b.t);
  }
  function hasContent(el) {
    if (el === document.body || el === document.documentElement) return false;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.opacity === '0') return false;
    if (/^(img|video|svg|input|button|textarea|select)$/.test(el.localName)) return true;
    if ([...el.childNodes].some(n => n.nodeType === 3 && n.nodeValue.trim())) return true;
    const bg = /rgba?\(([^)]+)\)/.exec(cs.backgroundColor), parts = bg ? bg[1].split(/[, /]+/) : [];
    return /url\(/.test(cs.backgroundImage) || (parts.length > 3 ? parseFloat(parts[3]) > 0.9 : parts.length === 3);
  }
  function lookAt(x, y) {
    const clean = list => list.filter(n => !isUi(n) && n !== document.documentElement);
    const under = clean(document.elementsFromPoint(x, y));
    // 3D canvases usually ignore the mouse, so let them show up in the stack for this one lookup.
    const canvases = [...new Set([...C().views().values()].map(v => v.renderer.domElement))].filter(n => n.isConnected);
    const styles = canvases.map(n => [n.style.getPropertyValue('pointer-events'), n.style.getPropertyPriority('pointer-events')]);
    canvases.forEach(n => n.style.setProperty('pointer-events', 'auto', 'important'));
    const stack = clean(document.elementsFromPoint(x, y));
    canvases.forEach((n, i) => {
      if (styles[i][0]) n.style.setProperty('pointer-events', styles[i][0], styles[i][1]);
      else n.style.removeProperty('pointer-events');
    });
    const hits = pick3d(x, y, stack);
    let use3d = false;
    if (hits.length) {
      const at = stack.findIndex(n => canvases.includes(n));
      use3d = at >= 0 && !stack.slice(0, at).some(hasContent);
    }
    return {under, hits, use3d};
  }
  const name3d = o => o.name || (typeof o.text === 'string' && o.text.trim() ? '"' + o.text.trim().slice(0, 24) + '"' : o.type || 'Object');
  function openTo(path) {
    const parts = path.split('/');
    for (let i = 1; i < parts.length; i++) {
      const p = parts.slice(0, i).join('/');
      if (i === 1) open3d.delete(p); else open3d.add(p);
    }
  }
  function select3d(obj, hits) {
    const path = C().pathOf(obj);
    if (!path) return;
    node3d = path; sel = null; tab = '3d'; hits3d = hits || []; filterText = '';
    openTo(path);
    reveal = true;
    remember(active);
    draw();
  }
  function rayOnPlane(ray, p, n) {
    const q = dot(ray.d, n);
    if (Math.abs(q) < 1e-12) return null;
    const t = ((p[0]-ray.o[0])*n[0] + (p[1]-ray.o[1])*n[1] + (p[2]-ray.o[2])*n[2]) / q;
    return [ray.o[0]+ray.d[0]*t, ray.o[1]+ray.d[1]*t, ray.o[2]+ray.d[2]*t];
  }

  const styleOp = (prop, value) => {
    const s = selector(sel), old = C().ops.find(o => o.kind === 'style' && o.sel === s && o.page === C().page());
    commit({kind: 'style', sel: s, value: {...(old ? old.value : {}), [prop]: value}},
           o => o.kind === 'style' && o.sel === s && o.page === C().page());
  };
  const replaceOp = (kind, value, extra) => {
    const s = selector(sel);
    commit({kind, sel: s, value, ...extra}, o => o.kind === kind && o.sel === s && o.page === C().page() &&
                                                 (!extra || o.name === extra.name));
  };
  function field(title, control) { return h('label', {class: 'f'}, h('span', {}, title), control); }
  function styleRow(prop, title, type) {
    const cs = getComputedStyle(sel), value = cs.getPropertyValue(prop).trim();
    const input = h('input', {value, 'data-style': prop, onchange: e => styleOp(prop, e.target.value.trim())});
    if (type !== 'color') return field(title, input);
    const pick = h('input', {type: 'color', value: hex(value), oninput: e => { input.value = e.target.value; },
                             onchange: e => styleOp(prop, e.target.value)});
    return field(title, h('div', {class: 'two'}, pick, input));
  }
  function readImage(file) {
    return new Promise((resolve, reject) => {
      if (file.size > 12 * 1024 * 1024) return reject(new Error('Choose an image under 12 MB.'));
      const r = new FileReader();
      r.onload = () => resolve(r.result);
      r.onerror = () => reject(new Error('Could not read that file.'));
      r.readAsDataURL(file);
    });
  }
  const filePicker = onData => h('input', {type: 'file', accept: 'image/*', onchange: e => {
    readImage(e.target.files[0]).then(onData).catch(err => toast(err.message, true));
  }});
  function insertAfter(markup) {
    const op = commit({kind: 'insert', sel: selector(sel), value: markup});
    C().applyNow();
    const made = document.querySelector('[data-rep-op="' + op.id + '"]');
    if (made) select(made);
  }
  function select(el, hits) {
    sel = el;
    node3d = null; hits3d = hits || []; hover3d = null;
    tab = 'page'; filterText = '';
    for (let n = el.parentElement; n; n = n.parentElement) domOpen.add(n);
    reveal = true;
    remember(active);
    draw();
  }

  function pageTab() {
    const out = [field('Page title', h('input', {value: document.title, 'data-k': 'title', onchange: e =>
      commit({kind: 'title', value: e.target.value}, o => o.kind === 'title' && o.page === C().page())}))];
    if (!sel || !sel.isConnected) {
      out.push(h('p', {class: 'hint'}, 'Click anything on the page to inspect it, also things in the 3D view. Drag what you selected to move it.'));
      return out;
    }
    const own = [...sel.childNodes].filter(n => n.nodeType === 3 && n.nodeValue.trim()).map(n => n.nodeValue.trim())[0];
    const text = sel.children.length ? own : sel.textContent;
    out.push(h('div', {class: 'crumb'}, h('b', {}, label(sel)),
      sel.parentElement && sel !== document.body ? h('button', {onclick: () => select(sel.parentElement)}, '↑ Parent') : null));
    if (under.length > 1 || hits3d.length) out.push(h('div', {class: 'chips'},
      hits3d.slice(0, 4).map(hit => h('button', {onclick: () => select3d(hit.obj, hits3d)}, '3D: ' + name3d(hit.obj).slice(0, 18))),
      under.slice(0, 7).map(el => h('button', {class: el === sel ? 'on' : '', onclick: () => select(el, hits3d)}, label(el).slice(0, 22)))));
    const isRoot = sel === document.body || sel === document.documentElement;
    if (!isRoot) out.push(replacePageBox());
    if (!isRoot) out.push(h('div', {class: 'row'},
      h('button', {'data-k': 'duplicate', onclick: () => { commit({kind: 'clone', sel: selector(sel)}); toast('Duplicated'); }}, 'Duplicate'),
      h('button', {class: 'bad', 'data-k': 'delete', onclick: () => {
        commit({kind: 'remove', sel: selector(sel)}); sel = null; draw(); }}, 'Delete')));
    if (text != null && sel.localName !== 'canvas') out.push(field('Text', h('textarea', {value: text, rows: 3, 'data-k': 'text',
      onchange: e => replaceOp('text', e.target.value)})));
    if (sel.localName === 'a') out.push(field('Link', h('input', {value: sel.getAttribute('href') || '', 'data-k': 'href',
      onchange: e => replaceOp('attr', e.target.value, {name: 'href'})})));
    if (sel.localName === 'img') {
      out.push(field('Image address', h('input', {value: sel.getAttribute('src') || '',
        onchange: e => replaceOp('attr', e.target.value, {name: 'src'})})));
      out.push(field('New image', filePicker(data => replaceOp('attr', data, {name: 'src'}))));
    }
    if (sel.localName === 'canvas') out.push(h('button', {class: 'wide', onclick: () => { tab = '3d'; draw(); }}, 'Open 3D scene controls'));
    out.push(h('h4', {}, 'Style'));
    for (const [p, t, k] of [['color', 'Text color', 'color'], ['background-color', 'Background', 'color'],
      ['font-size', 'Font size'], ['font-weight', 'Weight'], ['font-family', 'Font'], ['text-align', 'Align'],
      ['opacity', 'Opacity'], ['width', 'Width'], ['height', 'Height'], ['margin', 'Margin'], ['padding', 'Padding'],
      ['border', 'Border'], ['border-radius', 'Corners'], ['z-index', 'Layer']]) out.push(styleRow(p, t, k));
    const extra = h('input', {placeholder: 'property: value'});
    out.push(field('Other CSS', h('div', {class: 'two'}, extra, h('button', {onclick: () => {
      const m = /^\s*([-\w]+)\s*:\s*(.+?);?\s*$/.exec(extra.value);
      if (m) styleOp(m[1], m[2]); else toast('Write it as property: value', true);
    }}, 'Add'))));
    if (!isRoot) out.push(h('h4', {}, 'Add after this'), h('div', {class: 'row'},
      h('button', {'data-k': 'add-text', onclick: () => insertAfter('<p>New text</p>')}, 'Text'),
      h('button', {onclick: () => insertAfter('<button type="button">Button</button>')}, 'Button'),
      h('button', {onclick: () => insertAfter('<a href="#">New link</a>')}, 'Link')));
    if (!isRoot) out.push(field('Image', filePicker(data => {
      const img = document.createElement('img');
      img.src = data; img.style.maxWidth = '100%';
      insertAfter(img.outerHTML);
    })));
    const code = h('textarea', {value: sel.innerHTML.slice(0, 200000), rows: 5, spellcheck: false});
    out.push(h('h4', {}, 'HTML inside'), code, h('button', {class: 'wide', onclick: () => replaceOp('html', code.value)}, 'Apply HTML'));
    return out;
  }

  // ------------------------------------------------------------ replacing things with an image or text
  function shrinkImage(data) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        const k = Math.min(1, 2048 / Math.max(img.naturalWidth, img.naturalHeight));
        const c = document.createElement('canvas');
        c.width = Math.max(1, Math.round(img.naturalWidth * k));
        c.height = Math.max(1, Math.round(img.naturalHeight * k));
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        resolve(c.toDataURL('image/webp', 0.92));
      };
      img.onerror = () => reject(new Error('That image could not be opened.'));
      img.src = data;
    });
  }
  function localBox(obj) {
    const back = inv(obj.matrixWorld.elements), min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
    let used = 0;
    if (!back) return null;
    const walk = o => {
      if (used >= 300 || o.__repOwner) return;
      const q = o.geometry && bounds(o.geometry);
      if (q) {
        used++;
        for (const m of worldMatrices(o, 64)) {
          const to = times(back, m);
          for (let c = 0; c < 8; c++) {
            const p = pt(to, c&1 ? q.max[0] : q.min[0], c&2 ? q.max[1] : q.min[1], c&4 ? q.max[2] : q.min[2]);
            for (let k = 0; k < 3; k++) { min[k] = Math.min(min[k], p[k]); max[k] = Math.max(max[k], p[k]); }
          }
        }
      }
      (o.children || []).forEach(walk);
    };
    walk(obj);
    return used ? {min, max} : null;
  }
  function skinShape(obj) {
    const box = localBox(obj), view = viewOf(obj);
    if (!box || !view) return null;
    const m = obj.matrixWorld.elements, g = obj.geometry;
    const size = [0, 1, 2].map(k => (box.max[k] - box.min[k]) * Math.hypot(m[k*4], m[k*4+1], m[k*4+2]));
    const [a, b] = [0, 1, 2].sort((p, q) => size[q] - size[p]).slice(0, 2).sort();
    const c = 3 - a - b, surface = obj.isMesh && g && g.attributes && g.attributes.uv && !g.isInstancedBufferGeometry && typeof obj.text !== 'string';
    const aspect = Math.min(10, Math.max(0.1, (size[a] || 1e-6) / (size[b] || 1e-6)));
    const face = dirOf(m, c === 2 ? 0 : c === 0 ? 1 : 0, c === 1 ? -1 : 0, c === 2 ? 1 : 0), cam = view.camera.matrixWorld.elements;
    const toCam = [cam[12]-m[12], cam[13]-m[13], cam[14]-m[14]];
    return {mode: surface ? 'surface' : 'plane', aspect, min: box.min, max: box.max, axes: [a, b, c], flipU: dot(face, toCam) < 0};
  }
  // Outlined 3D text is several stacked copies, which have to change together.
  const twins = obj => typeof obj.text !== 'string' || !obj.text || !obj.parent ? [] :
    obj.parent.children.filter(o => o !== obj && o.text === obj.text && !o.__repOwner);
  function skin3d(path, content) {
    const obj = C().resolve(path), shape = obj && skinShape(obj);
    if (!shape) return toast('This object has no shape to put that on.', true);
    for (const twin of twins(obj)) edit3d(C().pathOf(twin), {visible: false});
    edit3d(path, {skin: {...shape, ...content}});
    setTimeout(() => {
      if (C().skinState(path) === 'failed') toast('This 3D object could not be replaced.', true);
    }, 900);
  }
  async function imageOn3d(path, data) {
    try { skin3d(path, {type: 'image', src: await shrinkImage(data)}); toast('Replaced'); }
    catch (err) { toast(err.message, true); }
  }
  async function restore3d(path) {
    const old = opOf(path), value = {...old.value}, obj = C().resolve(path);
    delete value.skin;
    for (const twin of obj ? twins(obj) : []) {
      const p = C().pathOf(twin), had = opOf(p);
      if (had) { const v = {...had.value}; delete v.visible; commit({kind: '3d', path: p, value: v}, o => o === had); }
    }
    commit({kind: '3d', path, value}, o => o.kind === '3d' && o.path === path && o.page === C().page());
    await persist();
    location.reload();
  }
  const pickButton = (title, key, onData) => h('label', {class: 'pick'}, title, h('input', {type: 'file', accept: 'image/*', 'data-k': key,
    onchange: e => readImage(e.target.files[0]).then(onData).catch(err => toast(err.message, true))}));
  function replace3dBox(path, obj) {
    if (!localBox(obj)) return [];
    const now = (opOf(path) || {value: {}}).value.skin, isText = now && now.type === 'text';
    const text = h('textarea', {rows: 2, placeholder: 'Write the new text', value: isText ? now.text : '', 'data-k': 'skin-text'});
    const color = h('input', {type: 'color', value: isText ? now.color : '#ffffff', 'data-k': 'skin-color'});
    const bg = h('input', {type: 'color', value: isText && now.bg ? now.bg : '#000000', 'data-k': 'skin-bg'});
    const clear = h('input', {type: 'checkbox', checked: !isText || !now.bg, 'data-k': 'skin-clear'});
    const hasOwnText = typeof obj.text === 'string';
    return [h('div', {class: 'swap'}, h('h4', {}, 'Replace this with'),
      pickButton('Choose image', 'skin-image', data => imageOn3d(path, data)),
      h('p', {class: 'hint'}, 'You can also drop an image on it, or paste one with Ctrl+V.'),
      hasOwnText ? null : [text, h('div', {class: 'row'}, field('Text color', color), field('Background', bg)),
        h('label', {class: 'check'}, clear, 'No background'),
        h('button', {class: 'wide', 'data-k': 'skin-apply', onclick: () => {
          if (!text.value.trim()) return toast('Write some text first', true);
          skin3d(path, {type: 'text', text: text.value, color: color.value, bg: clear.checked ? null : bg.value});
        }}, 'Use this text')],
      now ? h('button', {class: 'wide', 'data-k': 'skin-restore', onclick: () => restore3d(path)}, 'Restore original') : null)];
  }
  function swapElement(markup) {
    const s = selector(sel), op = commit({kind: 'insert', sel: s, value: markup});
    commit({kind: 'remove', sel: s});
    const made = document.querySelector('[data-rep-op="' + op.id + '"]');
    if (made) select(made);
    toast('Replaced');
  }
  function imageOnElement(data) {
    if (sel === document.body || sel === document.documentElement) return toast('Select something on the page first', true);
    if (sel.localName === 'img') { replaceOp('attr', data, {name: 'src'}); draw(); return toast('Replaced'); }
    if (/url\(/.test(getComputedStyle(sel).backgroundImage)) {
      styleOp('background-image', 'url("' + data + '")');
      styleOp('background-size', 'contain');
      styleOp('background-repeat', 'no-repeat');
      styleOp('background-position', 'center');
      return toast('Replaced');
    }
    const r = sel.getBoundingClientRect(), img = document.createElement('img');
    img.src = data;
    img.style.cssText = 'display:block;object-fit:contain;width:' + Math.round(r.width) + 'px;height:' + Math.round(r.height) + 'px';
    swapElement(img.outerHTML);
  }
  function textOnElement(value) {
    const r = sel.getBoundingClientRect(), box = document.createElement('div');
    box.textContent = value;
    box.style.cssText = 'display:flex;align-items:center;justify-content:center;text-align:center;width:' +
      Math.round(r.width) + 'px;min-height:' + Math.round(r.height) + 'px';
    swapElement(box.outerHTML);
  }
  function replacePageBox() {
    const media = /^(img|video|canvas|svg|picture|iframe)$/.test(sel.localName), text = h('input', {placeholder: 'Write the new text', 'data-k': 'swap-text'});
    return h('div', {class: 'swap'}, h('h4', {}, 'Replace this with'),
      pickButton('Choose image', 'swap-image', imageOnElement),
      media ? h('div', {class: 'two'}, text, h('button', {'data-k': 'swap-apply', onclick: () => {
        if (text.value.trim()) textOnElement(text.value); else toast('Write some text first', true);
      }}, 'Use text')) : null,
      h('p', {class: 'hint'}, 'You can also drop an image on it, or paste one with Ctrl+V.'));
  }
  function useImage(data) {
    if (node3d && node3d !== 'camera') imageOn3d(node3d, data);
    else if (sel) imageOnElement(data);
    else toast('Click what you want to replace first', true);
  }
  const imageFile = list => [...(list || [])].find(f => f.type.startsWith('image/'));

  const opOf = path => C().ops.find(o => o.kind === '3d' && o.path === path && o.page === C().page());
  function vector(title, key, v, path) {
    return field(title, h('div', {class: 'three'}, v[key].map((n, i) => h('input', {type: 'number', step: 'any', value: n,
      'data-k': key + i, onchange: e => {
        const next = v[key].slice();
        next[i] = parseFloat(e.target.value) || 0;
        edit3d(path, {[key]: next});
      }}))));
  }
  function edit3d(path, patch) {
    const old = opOf(path);
    commit({kind: '3d', path, value: {...(old ? old.value : {}), ...patch}},
           o => o.kind === '3d' && o.path === path && o.page === C().page());
    setTimeout(draw, 80);
  }
  function live3d(path, patch) {
    const old = opOf(path);
    C().preview({kind: '3d', path, page: C().page(), value: {...(old ? old.value : {}), ...patch}});
  }
  const nested = (path, key, name, value) => ({...((opOf(path) || {value: {}}).value[key] || {}), [name]: value});
  async function saveText(from, to) {
    if (from === to) return;
    try {
      const r = await fetch('/__replicator/text', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                   body: JSON.stringify({from, to})});
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || 'Could not save');
      if (data.missing && data.missing.length) alert('This 3D font has no letter for: ' + data.missing.join(' '));
      remember(true);
      location.reload();
    } catch (err) { toast(err.message, true); }
  }
  function textRow(s) {
    const T = window.__replicator_text;
    return h('input', {value: T.apply(s), title: s, 'data-text': s, onchange: e => saveText(s, e.target.value)});
  }
  function textureRow(path, t) {
    const name = t.slot.replace(/^u:/, '');
    const thumb = h('canvas', {class: 'thumb', width: 44, height: 44});
    if (t.image) try { thumb.getContext('2d').drawImage(t.image, 0, 0, 44, 44); } catch (_) {}
    const control = t.swap ? filePicker(data => edit3d(path, {textures: nested(path, 'textures', t.slot, data)}))
      : h('span', {class: 'hint'}, 'Packed or generated. Use Replace this with, above.');
    return h('div', {class: 'tex'}, thumb, h('div', {class: 'f'}, h('span', {}, name), control));
  }
  function uniformRow(path, u) {
    const put = value => edit3d(path, {uniforms: nested(path, 'uniforms', u.name, value)});
    const peek = value => live3d(path, {uniforms: nested(path, 'uniforms', u.name, value)});
    if (u.type === 'color') return field(u.name, h('input', {type: 'color', value: u.value,
      oninput: e => peek(e.target.value), onchange: e => put(e.target.value)}));
    if (u.type === 'number') return field(u.name, h('input', {type: 'number', step: 'any', value: u.value, 'data-k': 'u-' + u.name,
      oninput: e => { if (e.target.value !== '') peek(parseFloat(e.target.value)); },
      onchange: e => put(parseFloat(e.target.value) || 0)}));
    return field(u.name, h('div', {class: 'three'}, u.value.map((n, i) => h('input', {type: 'number', step: 'any', value: n, onchange: e => {
      const next = u.value.slice();
      next[i] = parseFloat(e.target.value) || 0;
      put(next);
    }}))));
  }
  function sliderRow(title, key, value, path) {
    return field(title, h('input', {type: 'range', min: 0, max: 1, step: 0.01, value, 'data-k': key,
      oninput: e => live3d(path, {[key]: parseFloat(e.target.value)}),
      onchange: e => edit3d(path, {[key]: parseFloat(e.target.value)})}));
  }
  function sceneTab() {
    const c = C();
    if (!c.tree().length) return [h('p', {class: 'hint'}, 'No Three.js scene has rendered yet. Other 3D engines cannot be inspected here, but their text is listed under Edit Text.')];
    const out = [], v = node3d && c.read3d(node3d);
    if (!v) out.push(h('p', {class: 'hint'}, 'Click something in the 3D view, or pick it in the list above.'));
    if (v) {
      const obj = c.resolve(node3d), parent = obj.parent;
      out.push(h('div', {class: 'crumb'}, h('b', {}, name3d(obj)), h('span', {class: 'btns'},
        parent ? h('button', {onclick: () => select3d(parent, hits3d)}, '↑ Parent') : null,
        h('button', {onclick: () => c.flash(node3d)}, 'Find'))));
      out.push(h('p', {class: 'hint'}, [v.type, v.material, v.vertices ? v.vertices + ' vertices' : null].filter(Boolean).join('  ·  ')));
      if (hits3d.length > 1 || under.length) out.push(h('div', {class: 'chips'},
        hits3d.slice(0, 7).map(hit => h('button', {class: hit.obj === obj ? 'on' : '', onclick: () => select3d(hit.obj, hits3d)}, name3d(hit.obj).slice(0, 22))),
        under[0] ? h('button', {onclick: () => select(under[0])}, 'HTML: ' + label(under[0]).slice(0, 16)) : null));
      if (node3d !== 'camera') out.push(...replace3dBox(node3d, obj));
      const words = c.texts3d(node3d);
      if (words.own !== null) out.push(field('Text', h('textarea', {value: (opOf(node3d) || {value: {}}).value.text ?? words.own, rows: 2, 'data-k': 'text3d',
        onchange: e => {
          for (const twin of twins(obj)) edit3d(c.pathOf(twin), {text: e.target.value});
          edit3d(node3d, {text: e.target.value});
        }})));
      if (words.drawn.length) out.push(h('div', {class: 'f'}, h('span', {}, 'Text on this object'), words.drawn.slice(0, 30).map(textRow)));
      out.push(h('label', {class: 'check'}, h('input', {type: 'checkbox', checked: v.visible, 'data-k': 'visible',
        onchange: e => edit3d(node3d, {visible: e.target.checked})}), 'Visible'));
      out.push(vector('Position', 'position', v, node3d), vector('Rotation°', 'rotation', v, node3d));
      if (node3d !== 'camera') out.push(vector('Scale', 'scale', v, node3d));
      if (v.fov !== undefined) out.push(field('Field of view', h('input', {type: 'number', value: v.fov,
        onchange: e => edit3d(node3d, {fov: parseFloat(e.target.value) || v.fov})})));
      for (const [key, title] of [['color', 'Color'], ['emissive', 'Glow']]) if (v[key])
        out.push(field(title, h('input', {type: 'color', value: v[key], 'data-k': key === 'color' ? 'color3d' : key,
          oninput: e => live3d(node3d, {[key]: e.target.value}), onchange: e => edit3d(node3d, {[key]: e.target.value})})));
      if (v.opacity !== undefined) out.push(sliderRow('Opacity', 'opacity', v.opacity, node3d));
      if (v.roughness !== undefined) out.push(sliderRow('Roughness', 'roughness', v.roughness, node3d));
      if (v.metalness !== undefined) out.push(sliderRow('Metalness', 'metalness', v.metalness, node3d));
      if (v.wireframe !== undefined) out.push(h('label', {class: 'check'}, h('input', {type: 'checkbox', checked: v.wireframe,
        onchange: e => edit3d(node3d, {wireframe: e.target.checked})}), 'Wireframe'));
      const tex = c.textures3d(node3d);
      if (tex.length) out.push(h('h4', {}, 'Textures'), tex.map(t => textureRow(node3d, t)));
      if (v.uniforms.length) out.push(h('h4', {}, 'Shader values'), v.uniforms.map(u => uniformRow(node3d, u)));
    }
    const T = window.__replicator_text;
    if (T) {
      const q = filterText.toLowerCase();
      const all = [...new Set([...T.scene(), ...T.drawn()])].filter(s => !q || s.toLowerCase().includes(q));
      if (all.length) out.push(h('h4', {}, 'All text in WebGL (' + all.length + ')'), all.slice(0, 60).map(textRow));
    }
    return out;
  }

  // ------------------------------------------------------------ the tree, like the Elements panel
  // ------------------------------------------------------------ changes for the whole site
  const siteOp = (kind, key) => o => o.kind === kind && !o.page && (!key || o.from === key || o.name === key);
  function scanSite() {
    const colors = new Map(), fonts = new Map(), c = C();
    const add = (value, n) => {
      const p = c.parseColor(value);
      if (p && p.a > 0.05) colors.set(p.hex, (colors.get(p.hex) || 0) + n);
    };
    for (const el of [document.body, ...[...document.body.querySelectorAll('*')].slice(0, 3000)]) {
      if (skipEl(el)) continue;
      const cs = getComputedStyle(el), hasText = !!ownText(el);
      if (hasText) add(cs.color, 2);
      add(cs.backgroundColor, 1);
      if (parseFloat(cs.borderTopWidth) > 0) add(cs.borderTopColor, 1);
      if (hasText) {
        const f = cs.fontFamily.split(',')[0].trim().replace(/^["']|["']$/g, '');
        if (f) fonts.set(f, (fonts.get(f) || 0) + 1);
      }
    }
    const top = m => [...m].sort((a, b) => b[1] - a[1]).slice(0, 14).map(x => x[0]);
    return {colors: top(colors), fonts: top(fonts).slice(0, 6)};
  }
  async function saveAndReload() { await persist(); location.reload(); }
  function setColor(from, to) {
    const had = C().ops.some(siteOp('recolor', from));
    commit({kind: 'recolor', page: null, from, to}, siteOp('recolor', from));
    if (had) saveAndReload();
    else { C().applyNow(); toast('Color changed on the whole site'); }
  }
  function setFont(from, to, src) {
    if (!to.trim()) return;
    commit({kind: 'font', page: null, from, to: to.trim(), src}, siteOp('font', from));
    saveAndReload();
  }
  function siteTab() {
    const c = C(), out = [], scan = scanSite(), ops = c.ops;
    const from = h('input', {placeholder: 'Text to find', 'data-k': 'all-from'}), to = h('input', {placeholder: 'New text', 'data-k': 'all-to'});
    out.push(h('div', {class: 'swap'}, h('h4', {}, 'Replace text everywhere'), from, to,
      h('button', {class: 'wide', 'data-k': 'all-apply', onclick: () => {
        if (from.value) saveText(from.value, to.value); else toast('Write the text to find', true);
      }}, 'Replace on every page')));
    const changed = ops.filter(o => o.kind === 'recolor' && !o.page);
    const shownColors = [...changed.map(o => ({from: o.from, now: o.to})),
      ...scan.colors.filter(x => !changed.some(o => o.to === x || o.from === x)).map(x => ({from: x, now: x}))];
    out.push(h('h4', {}, 'Colors'), h('div', {class: 'swatches'}, shownColors.map(x =>
      h('input', {type: 'color', value: x.now, title: x.from, 'data-color': x.from, onchange: e => setColor(x.from, e.target.value)}))));
    out.push(h('p', {class: 'hint'}, 'Click a color to change it everywhere on the site.'));
    const fontOps = ops.filter(o => o.kind === 'font' && !o.page);
    const fontRows = [...fontOps.map(o => ({from: o.from, now: o.to})),
      ...scan.fonts.filter(f => !fontOps.some(o => o.to === f || o.from === f)).map(f => ({from: f, now: f}))];
    out.push(h('h4', {}, 'Fonts'), fontRows.map((x, i) => h('div', {class: 'two'},
      h('input', {value: x.now, title: x.from, 'data-font': x.from, onchange: e => setFont(x.from, e.target.value)}),
      h('label', {class: 'small'}, 'File', h('input', {type: 'file', accept: '.woff2,.woff,.ttf,.otf', onchange: e =>
        readImage(e.target.files[0]).then(data => setFont(x.from, 'Replicator Font ' + (i + 1), data)).catch(err => toast(err.message, true))})))));
    const meta = document.querySelector('meta[name="description"]');
    out.push(h('h4', {}, 'Search and sharing'),
      field('Page title', h('input', {value: document.title, 'data-k': 'title', onchange: e =>
        commit({kind: 'title', value: e.target.value}, o => o.kind === 'title' && o.page === c.page())})),
      field('Description', h('textarea', {rows: 2, value: meta ? meta.content : '', 'data-k': 'description', onchange: e =>
        commit({kind: 'meta', page: null, name: 'description', value: e.target.value}, siteOp('meta', 'description'))})),
      h('div', {class: 'f'}, h('span', {}, 'Tab icon'), pickButton('Choose icon', 'favicon', data =>
        { commit({kind: 'favicon', page: null, value: data}, siteOp('favicon')); toast('Icon changed'); })));
    const pics = [...document.images].filter(i => !isUi(i) && i.getBoundingClientRect().width > 1).slice(0, 40);
    if (pics.length) out.push(h('h4', {}, 'Images on this page (' + pics.length + ')'), h('div', {class: 'pics'}, pics.map(img =>
      h('button', {title: img.alt || img.currentSrc, onclick: () => { img.scrollIntoView({block: 'center'}); under = []; select(img); }},
        h('img', {src: img.currentSrc || img.src, alt: ''})))));
    const links = [...document.querySelectorAll('a[href]')].filter(a => !isUi(a)).slice(0, 50);
    if (links.length) out.push(h('h4', {}, 'Links on this page (' + links.length + ')'), links.map(a => field((a.textContent.trim() || a.getAttribute('aria-label') || 'Link').slice(0, 40),
      h('input', {value: a.getAttribute('href'), onchange: e => {
        const s = selector(a);
        commit({kind: 'attr', sel: s, name: 'href', value: e.target.value}, o => o.kind === 'attr' && o.sel === s && o.name === 'href' && o.page === c.page());
      }}))));
    return out;
  }

  function row(o) {
    return h('button', {class: o.on ? 'on' : '', style: 'padding-left:' + (4 + Math.min(o.depth, 12) * 11) + 'px',
                        'data-path': o.path, onclick: o.pick, onmouseenter: o.enter, onmouseleave: o.leave},
      h('i', {class: 'car', onclick: e => { e.stopPropagation(); if (o.toggle) o.toggle(); }}, o.kids ? (o.open ? '▾' : '▸') : ''),
      h('span', {class: 'name'}, o.text), o.note ? h('span', {class: 'dim'}, o.note) : null, o.end || null);
  }
  const skipEl = el => isUi(el) || /^(script|style|noscript|template|link|meta)$/.test(el.localName);
  const kidsOf = el => [...el.children].filter(n => !skipEl(n));
  const ownText = el => [...el.childNodes].filter(n => n.nodeType === 3 && n.nodeValue.trim()).map(n => n.nodeValue.trim()).join(' ');
  function domRow(el, depth) {
    const kids = kidsOf(el).length, isOpen = domOpen.has(el);
    return row({depth, kids, open: isOpen, on: el === sel, text: label(el), note: ownText(el).slice(0, 40),
      pick: () => { under = []; select(el); },
      enter: () => { hover = el; hover3d = null; }, leave: () => { hover = null; },
      toggle: () => { isOpen ? domOpen.delete(el) : domOpen.add(el); draw(); }});
  }
  function domRows() {
    const out = [], q = filterText.toLowerCase();
    if (q) {
      for (const el of document.body.querySelectorAll('*')) {
        if (out.length >= 300) break;
        if (!skipEl(el) && !el.closest('script,style') && (label(el) + ' ' + ownText(el)).toLowerCase().includes(q)) out.push(domRow(el, 0));
      }
      return out;
    }
    const walk = (el, depth) => {
      if (out.length >= 900) return;
      out.push(domRow(el, depth));
      if (domOpen.has(el)) kidsOf(el).forEach(k => walk(k, depth + 1));
    };
    walk(document.body, 0);
    return out;
  }
  function sceneRows() {
    const c = C(), q = filterText.toLowerCase(), out = [];
    let hide = Infinity;
    for (const n of c.tree()) {
      if (out.length >= 900) break;
      const text = n.label !== n.type ? n.type : '';
      if (q) { if (!(n.label + ' ' + n.type).toLowerCase().includes(q)) continue; }
      else {
        if (n.depth > hide) continue;
        hide = Infinity;
      }
      const isOpen = open3d.has(n.path) !== (n.depth === 0);
      if (!q && n.kids && !isOpen) hide = n.depth;
      out.push(row({depth: q ? 0 : n.depth, kids: !q && n.kids, open: isOpen, on: n.path === node3d, path: n.path, text: n.label, note: text,
        pick: () => { node3d = n.path; sel = null; hits3d = []; remember(active); draw(); },
        enter: () => { hover3d = c.resolve(n.path); hover = null; }, leave: () => { hover3d = null; },
        toggle: () => { open3d.has(n.path) ? open3d.delete(n.path) : open3d.add(n.path); draw(); },
        end: n.path === 'camera' ? null : h('i', {class: 'eye' + (n.visible ? '' : ' off'), title: 'Show or hide', onclick: e => {
          e.stopPropagation();
          edit3d(n.path, {visible: !n.visible});
        }}, n.visible ? '●' : '○')}));
    }
    return out;
  }

  function draw() {
    if (!active) return;
    panel.className = 'panel ' + side;
    const scroll = body.scrollTop, focused = root.activeElement && root.activeElement.dataset.k;
    root.querySelectorAll('[data-tab]').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
    root.querySelector('[data-k=interact]').textContent = interact ? 'Use page: on' : 'Use page: off';
    search.placeholder = tab === 'page' ? 'Search tags and text...' : 'Search 3D objects and text...';
    if (search.value !== filterText) search.value = filterText;
    const keep = list.scrollTop;
    root.querySelector('.pane').style.display = tab === 'site' ? 'none' : '';
    list.replaceChildren(...(tab === 'page' ? domRows() : tab === '3d' ? sceneRows() : []));
    list.scrollTop = keep;
    body.replaceChildren(...(tab === 'page' ? pageTab() : tab === '3d' ? sceneTab() : siteTab()).flat(2).filter(Boolean));
    body.scrollTop = scroll;
    if (focused) { const n = body.querySelector('[data-k="' + focused + '"]'); if (n) n.focus(); }
    if (reveal) {
      reveal = false;
      const on = list.querySelector('button.on');
      if (on) list.scrollTop = on.offsetTop - list.clientHeight / 2;
    }
    if (tab === '3d' && !C().tree().length && !draw.wait)
      draw.wait = setTimeout(() => { draw.wait = 0; draw(); }, 700);
  }
  function build() {
    host = h('div', {id: '__replicator_editor_host'});
    host.style.all = 'initial';
    document.documentElement.append(host);
    root = host.attachShadow({mode: 'open'});
    root.append(h('style', {}, `
      :host{cursor:default !important}
      *{box-sizing:border-box;font:12px Segoe UI,system-ui,sans-serif}
      input,textarea{cursor:text}input[type=color],input[type=range],input[type=checkbox],input[type=file]{cursor:pointer}
      .panel{position:fixed;top:0;bottom:0;width:360px;z-index:2147483646;background:#0b0d12;color:#e8ebf0;display:flex;flex-direction:column;box-shadow:0 0 24px #0008}
      .right{right:0}.left{left:0}.bar{display:flex;gap:5px;padding:8px;border-bottom:1px solid #2a303c;flex-wrap:wrap}
      .body,.tree{overscroll-behavior:contain}
      .swap{display:flex;flex-direction:column;gap:6px;padding:9px;border:1px solid #3a4a12;border-radius:7px;background:#151a10}.swap h4{margin:0}
      .swatches{display:grid;grid-template-columns:repeat(7,1fr);gap:5px}.small{display:grid;place-items:center;background:#1a1e27;border:1px solid #2a303c;border-radius:6px;padding:0 9px;cursor:pointer}.small input{display:none}
      .pics{display:grid;grid-template-columns:repeat(4,1fr);gap:5px}.pics button{padding:2px;height:62px}.pics img{width:100%;height:100%;object-fit:contain}
      .pick{display:block;text-align:center;font-weight:600;background:#c6f135;color:#0b0d12;border-radius:6px;padding:7px 8px;cursor:pointer}.pick:hover{background:#d8ff57}.pick input{display:none}
      .pane{flex:none;height:36vh;min-height:90px;max-height:75vh;resize:vertical;overflow:hidden;display:flex;flex-direction:column;gap:5px;padding:8px;border-bottom:1px solid #2a303c;background:#12151c}
      .body{flex:1;min-height:0;overflow:auto;padding:10px;display:flex;flex-direction:column;gap:8px}
      button{background:#1a1e27;color:#e8ebf0;border:1px solid #2a303c;border-radius:6px;padding:6px 8px;cursor:pointer}
      button:hover{background:#2a303c}button.on{background:#c6f135;border-color:#c6f135;color:#0b0d12}.bad{background:#3a1b19;border-color:#3a1b19;color:#ff6b5e}
      input,textarea,select{width:100%;min-width:0;background:#1a1e27;color:#e8ebf0;border:1px solid #3a4250;border-radius:5px;padding:5px}
      input[type=color]{padding:1px;height:27px}input[type=checkbox]{width:auto}input[type=range]{padding:0;accent-color:#c6f135}textarea{resize:vertical;font-family:Consolas,monospace}
      .f{display:grid;gap:3px}.f>span,.hint{color:#8b94a5}.hint{margin:0}.two{display:grid;grid-template-columns:44px 1fr;gap:5px}.two:has(>button),.two:has(>.small){grid-template-columns:1fr auto}
      .three{display:grid;grid-template-columns:repeat(3,1fr);gap:4px}.row{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:5px}
      .crumb{display:flex;justify-content:space-between;align-items:center;gap:8px}.crumb b{overflow-wrap:anywhere;color:#c6f135}.btns{display:flex;gap:4px;flex:none}
      .chips{display:flex;flex-wrap:wrap;gap:4px}.chips button{padding:3px 6px;font-size:11px}h4{margin:6px 0 0;color:#e8ebf0;font-weight:700}
      .check{display:flex;gap:6px;align-items:center}.wide{width:100%}.tree{position:relative;flex:1;min-height:0;overflow:auto;display:flex;flex-direction:column}
      .tree button{flex:none;display:flex;align-items:center;gap:4px;width:100%;text-align:left;border:0;border-radius:3px;background:transparent;padding-top:2px;padding-bottom:2px;padding-right:4px;white-space:nowrap;overflow:hidden}
      .tree button:hover{background:#242a35}.tree button.on{background:#c6f135;color:#0b0d12}.tree button.on .dim,.tree button.on .car,.tree button.on .eye{color:#28330f}
      .car{flex:none;width:12px;font-style:normal;color:#8b94a5;text-align:center}.name{flex:none;max-width:70%;overflow:hidden;text-overflow:ellipsis}
      .dim{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;color:#6e7788;font-size:11px}.eye{margin-left:auto;flex:none;font-style:normal;color:#c6f135;padding:0 3px}.eye.off{color:#566072}
      .tex{display:grid;grid-template-columns:44px 1fr;gap:7px;align-items:center}.thumb{width:44px;height:44px;border-radius:4px;background:#1a1e27}
      .box{position:fixed;pointer-events:none;z-index:2147483645;display:none}
      .hover{outline:1px dashed #c6f135;background:#c6f1350d}.sel{outline:2px solid #c6f135;background:#c6f13514}
      .tag{position:fixed;pointer-events:none;z-index:2147483645;display:none;background:#c6f135;color:#0b0d12;padding:2px 6px;border-radius:3px;font-size:11px;white-space:nowrap}
      .toast{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:2147483647;color:#0b0d12;padding:8px 14px;border-radius:7px;display:none}`));
    hoverBox = h('div', {class: 'box hover'});
    selBox = h('div', {class: 'box sel'});
    tagBox = h('div', {class: 'tag'});
    toastBox = h('div', {class: 'toast'});
    body = h('div', {class: 'body'});
    list = h('div', {class: 'tree'});
    search = h('input', {'data-k': 'search', oninput: e => { filterText = e.target.value; draw(); }});
    panel = h('div', {class: 'panel ' + side},
      h('div', {class: 'bar'},
        h('button', {'data-tab': 'page', onclick: () => { tab = 'page'; filterText = ''; reveal = true; draw(); }}, 'Page'),
        h('button', {'data-tab': '3d', onclick: () => { tab = '3d'; filterText = ''; reveal = true; draw(); }}, '3D'),
        h('button', {'data-tab': 'site', onclick: () => { tab = 'site'; filterText = ''; remember(true); draw(); }}, 'Site'),
        h('button', {'data-k': 'interact', onclick: () => { interact = !interact; pointer(); draw(); }}, ''),
        h('button', {onclick: () => { side = side === 'right' ? 'left' : 'right'; remember(true); draw(); }}, '⇄'),
        h('button', {'data-k': 'undo', onclick: () => jump(past, future)}, 'Undo'),
        h('button', {'data-k': 'redo', onclick: () => jump(future, past)}, 'Redo'),
        h('button', {class: 'bad', onclick: async () => {
          if (!confirm('Remove all edits made with this editor on every page?')) return;
          past.push(C().ops); future = []; C().setOps([]); await persist(); location.reload();
        }}, 'Reset'),
        h('button', {'data-k': 'close', onclick: close}, '✕')),
      h('div', {class: 'pane'}, search, list),
      body);
    root.append(hoverBox, selBox, tagBox, panel, toastBox);
  }
  function setPill(display) {  // the editor panel would otherwise sit underneath it
    const pill = document.getElementById('__replicator_ui_host');
    if (pill) pill.style.display = display;
  }
  function pointer() {
    C().showCursor(!active ? null : interact ? 'auto' : 'default');
    if (active && document.pointerLockElement && document.exitPointerLock) document.exitPointerLock();
  }
  document.addEventListener('pointerlockchange', () => { if (active) pointer(); });
  function open() {
    if (!host) build();
    host.style.display = '';
    setPill('none');
    active = true;
    pointer();
    remember(true);
    draw();
    requestAnimationFrame(tick);
  }
  function close() {
    active = false;
    pointer();
    host.style.display = 'none';
    C().preview(null);
    setPill('');
    remember(false);
  }

  const blocked = e => active && !interact && !e.composedPath().includes(host) && !isUi(e.composedPath()[0]) &&
                       !e.composedPath().some(n => n && n.id === '__replicator_ui_host');
  const stop = e => { e.preventDefault(); e.stopImmediatePropagation(); };
  let mouseX = 0, mouseY = 0, hoverQueued = false;
  function queueHover() {
    if (hoverQueued) return;
    hoverQueued = true;
    setTimeout(() => {
      hoverQueued = false;
      if (!active || interact || drag || drag3d) return;
      const seen = lookAt(mouseX, mouseY);
      hover3d = seen.use3d && !seen.hits[0].soft ? seen.hits[0].obj : null;
      hover = seen.under[0] || null;
    }, 45);
  }
  function moveDrag3d(e) {
    const d = drag3d, dx = e.clientX - d.startX, dy = e.clientY - d.startY;
    if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
    if (!d.moved) return;
    if (e.shiftKey) {
      d.patch = {rotation: [d.rotation[0] + dy * 0.5, d.rotation[1] + dx * 0.5, d.rotation[2]].map(n => Math.round(n * 10) / 10)};
    } else {
      const ray = makeRay(d.view, e.clientX, e.clientY), at = ray && rayOnPlane(ray, d.point, d.normal);
      if (!at) return;
      const world = [at[0]-d.start[0], at[1]-d.start[1], at[2]-d.start[2]];
      const local = d.parent ? dirOf(d.parent, ...world) : world;
      d.patch = {position: d.position.map((n, i) => Math.round((n + local[i]) * 10000) / 10000)};
    }
    live3d(d.path, d.patch);
  }
  function startDrag3d(e, seen) {
    if (!node3d || node3d === 'camera' || !seen.use3d) return false;
    const c = C(), obj = c.resolve(node3d);
    if (!obj) return false;
    const inside = o => { for (; o; o = o.parent) if (o === obj) return true; return false; };
    if (!seen.hits.some(hit => inside(hit.obj))) return false;
    const view = viewOf(obj), v = c.read3d(node3d);
    if (!view) return false;
    const m = obj.matrixWorld.elements, cw = view.camera.matrixWorld.elements, point = [m[12], m[13], m[14]];
    const normal = [-cw[8], -cw[9], -cw[10]], ray = makeRay(view, e.clientX, e.clientY), start = ray && rayOnPlane(ray, point, normal);
    if (!start) return false;
    drag3d = {path: node3d, view, point, normal, start, startX: e.clientX, startY: e.clientY, position: v.position, rotation: v.rotation,
              parent: obj.parent ? inv(obj.parent.matrixWorld.elements) : null};
    return true;
  }
  addEventListener('mousemove', e => {
    mouseX = e.clientX; mouseY = e.clientY;
    if (drag3d) { stop(e); moveDrag3d(e); }
    else if (drag) {
      stop(e);
      const dx = e.clientX - drag.startX, dy = e.clientY - drag.startY;
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
      if (drag.moved) {
        drag.x = drag.baseX + dx; drag.y = drag.baseY + dy;
        drag.el.style.setProperty('translate', drag.x + 'px ' + drag.y + 'px', 'important');
      }
    } else if (blocked(e)) queueHover();
  }, true);
  // Only hide these from the page: cancelling pointerdown would also cancel mousedown.
  for (const type of ['pointerdown', 'pointerup', 'pointermove', 'touchstart', 'touchend'])
    addEventListener(type, e => { if (blocked(e)) e.stopImmediatePropagation(); }, {capture: true, passive: true});
  for (const type of ['dblclick', 'contextmenu'])
    addEventListener(type, e => { if (blocked(e)) stop(e); }, true);
  addEventListener('mousedown', e => {
    if (!blocked(e)) return;
    stop(e);
    const seen = lookAt(e.clientX, e.clientY);
    if (startDrag3d(e, seen)) return;
    const t = seen.under[0];
    if (sel && t && (t === sel || sel.contains(t)) && sel !== document.body) {
      const s = selector(sel), old = C().ops.find(o => o.kind === 'move' && o.sel === s && o.page === C().page());
      drag = {el: sel, sel: s, startX: e.clientX, startY: e.clientY, baseX: old ? old.value.x : 0, baseY: old ? old.value.y : 0};
    }
  }, true);
  addEventListener('mouseup', e => {
    if (drag3d) {
      stop(e);
      const d = drag3d;
      drag3d = null;
      C().preview(null);
      if (d.moved && d.patch) { edit3d(d.path, d.patch); dragEnded = Date.now(); }
    } else if (drag) {
      stop(e);
      const d = drag;
      drag = null;
      if (d.moved) {
        commit({kind: 'move', sel: d.sel, value: {x: Math.round(d.x), y: Math.round(d.y)}},
               o => o.kind === 'move' && o.sel === d.sel && o.page === C().page());
        dragEnded = Date.now();
      }
    } else if (blocked(e)) stop(e);
  }, true);
  addEventListener('click', e => {
    if (!blocked(e)) return;
    stop(e);
    if (Date.now() - dragEnded < 120) return;  // the click that ends a drag
    const seen = lookAt(e.clientX, e.clientY);
    under = seen.under;
    if (seen.use3d) select3d(seen.hits[0].obj, seen.hits);
    else if (under[0]) select(under[0], seen.hits);
  }, true);
  addEventListener('keydown', e => {
    if (e.altKey && (e.key === 'e' || e.key === 'E')) { e.preventDefault(); active ? close() : open(); }
    else if (active && e.key === 'Escape') { sel = null; node3d = null; hits3d = []; remember(true); draw(); }
  }, true);
  addEventListener('dragover', e => {
    if (!active || ![...e.dataTransfer.types].includes('Files')) return;
    e.preventDefault(); e.stopImmediatePropagation();
    e.dataTransfer.dropEffect = 'copy';
    mouseX = e.clientX; mouseY = e.clientY;
    queueHover();
  }, true);
  addEventListener('drop', e => {
    if (!active || ![...e.dataTransfer.types].includes('Files')) return;
    e.preventDefault(); e.stopImmediatePropagation();
    const file = imageFile(e.dataTransfer.files);
    if (!file) return toast('Drop an image file', true);
    if (!e.composedPath().includes(host)) {
      const seen = lookAt(e.clientX, e.clientY);
      under = seen.under;
      if (seen.use3d) select3d(seen.hits[0].obj, seen.hits);
      else if (under[0]) select(under[0], seen.hits);
    }
    readImage(file).then(useImage).catch(err => toast(err.message, true));
  }, true);
  addEventListener('paste', e => {
    if (!active) return;
    const file = imageFile(e.clipboardData && e.clipboardData.files);
    if (!file) return;
    e.preventDefault(); e.stopImmediatePropagation();
    readImage(file).then(useImage).catch(err => toast(err.message, true));
  }, true);
  window.__replicator_editor = {open, close};
  if (saved.open) {
    if (document.readyState === 'loading') addEventListener('DOMContentLoaded', () => setTimeout(open, 200));
    else setTimeout(open, 200);
  }
})();
"""
