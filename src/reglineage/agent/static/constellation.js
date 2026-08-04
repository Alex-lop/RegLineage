import * as THREE from '/static/vendor/three.module.min.js';

const canvas = document.querySelector('#constellation');
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
const mobile = matchMedia('(max-width: 720px)').matches;
let renderer;

try {
  renderer = new THREE.WebGLRenderer({canvas, alpha: true, antialias: true});
} catch (error) {
  console.warn('Constellation unavailable; workflow remains fully usable.', error);
}

if (renderer) {
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(42, 1, .1, 100);
  camera.position.set(0, 0, 12);
  renderer.setClearColor(0x000000, 0);
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.5));

  const fieldCount = mobile ? 14 : 34;
  const fieldPositions = new Float32Array(fieldCount * 3);
  const fieldSeeds = [];
  for (let i = 0; i < fieldCount; i += 1) {
    const seed = [Math.random() * 18 - 9, Math.random() * 10 - 5, Math.random() * 3 - 2];
    fieldSeeds.push(seed);
    fieldPositions.set(seed, i * 3);
  }
  const fieldGeometry = new THREE.BufferGeometry();
  fieldGeometry.setAttribute('position', new THREE.BufferAttribute(fieldPositions, 3));
  const field = new THREE.Points(
    fieldGeometry,
    new THREE.PointsMaterial({color: 0x1A5FFF, size: .045, transparent: true, opacity: .24})
  );
  scene.add(field);

  const specs = [
    ['source', 0x1A5FFF], ['source', 0x1A5FFF], ['source', 0x1A5FFF], ['source', 0x1A5FFF],
    ['context', 0x111111], ['context', 0x111111], ['plan', 0x1A5FFF],
    ['rejected', 0xB3232F], ['job', 0x111111], ['output', 0x1A5FFF], ['document', 0x111111],
  ];
  const nodes = specs.map(([kind, color]) => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0], 3));
    const point = new THREE.Points(geometry, new THREE.PointsMaterial({
      color,
      size: kind === 'output' ? .18 : .13,
      transparent: true,
      opacity: 0,
      sizeAttenuation: true,
    }));
    point.userData = {kind, target: new THREE.Vector3(), targetOpacity: 0};
    scene.add(point);
    return point;
  });

  const makeLine = (from, to, color = 0x1A5FFF) => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0, 0, 0, 0], 3));
    const line = new THREE.Line(geometry, new THREE.LineBasicMaterial({
      color, transparent: true, opacity: 0,
    }));
    line.userData = {from, to, targetOpacity: 0};
    scene.add(line);
    return line;
  };
  const planningLines = [
    makeLine(0, 6), makeLine(1, 6), makeLine(2, 6), makeLine(3, 6),
    makeLine(4, 6, 0x5B5B56), makeLine(5, 6, 0x5B5B56),
  ];
  const lineageLines = [
    makeLine(0, 8), makeLine(1, 8), makeLine(2, 8), makeLine(3, 8), makeLine(8, 9),
  ];

  const ringGeometry = new THREE.BufferGeometry();
  const ringPositions = [];
  for (let i = 0; i < 64; i += 1) {
    const angle = i / 64 * Math.PI * 2;
    ringPositions.push(Math.cos(angle) * .42, Math.sin(angle) * .42, 0);
  }
  ringGeometry.setAttribute('position', new THREE.Float32BufferAttribute(ringPositions, 3));
  const ring = new THREE.LineLoop(
    ringGeometry,
    new THREE.LineBasicMaterial({color: 0x16784B, transparent: true, opacity: 0})
  );
  ring.userData.targetOpacity = 0;
  scene.add(ring);

  const layouts = {
    intent: [
      [-4.4, 1.8, 0], [-4.7, .4, 0], [-4.2, -1.1, 0], [-3.2, -2.1, 0],
      [3.8, 1.25, 0], [4.2, -.7, 0], [0, 0, 0], [6.8, -2.6, 0],
      [.4, 0, 0], [3.4, 0, 0], [4.2, .8, 0],
    ],
    plan: [
      [-4.5, 1.8, 0], [-4.7, .45, 0], [-4.3, -1, 0], [-3.4, -2, 0],
      [-1.7, 2.2, 0], [-1.4, -2.1, 0], [0, 0, 0], [6.4, -2.8, 0],
      [1.2, 0, 0], [4.2, 0, 0], [4.8, .9, 0],
    ],
    execution: [
      [-4.5, 2.1, 0], [-4.8, .7, 0], [-4.7, -.8, 0], [-4.2, -2.1, 0],
      [-2.2, 2.8, -1], [-2.2, -2.8, -1], [-1.4, 0, -1], [7, -3, -1],
      [0, 0, 0], [4.1, 0, 0], [4.8, .8, 0],
    ],
    publication: [
      [-4.5, 2.1, 0], [-4.8, .7, 0], [-4.7, -.8, 0], [-4.2, -2.1, 0],
      [-2.2, 2.8, -1], [-2.2, -2.8, -1], [-1.4, 0, -1], [7, -3, -1],
      [0, 0, 0], [4.1, 0, 0], [4.75, .7, 0],
    ],
  };
  const cameraFocus = {intent: -1.2, plan: -.5, execution: 0, publication: .5, trust: 1};
  let visual = window.reglineageVisualState || {state: 'NEW', scene: 'intent'};
  let pointerX = 0;
  let pointerY = 0;
  let frame = 0;
  let startTime = performance.now();

  function phaseFor(detail) {
    if (detail.hasPublication) return 'publication';
    if (detail.hasExecution) return 'execution';
    if (detail.hasPlan) return 'plan';
    if (detail.hasIntent) return 'intent';
    return 'initial';
  }

  function applyVisual(detail) {
    visual = detail;
    const phase = phaseFor(detail);
    const layout = layouts[phase === 'initial' ? 'intent' : phase];
    const visible = phase === 'initial' ? 0 : phase === 'intent' ? 6 : phase === 'plan' ? 8 : phase === 'execution' ? 10 : 11;
    nodes.forEach((node, index) => {
      node.userData.target.set(...layout[index]);
      node.userData.targetOpacity = index < visible ? (['context', 'document'].includes(node.userData.kind) ? .42 : .72) : 0;
    });
    const planVisible = phase === 'plan';
    const lineageVisible = ['execution', 'publication'].includes(phase);
    planningLines.forEach(line => line.userData.targetOpacity = planVisible ? .14 : 0);
    lineageLines.forEach(line => line.userData.targetOpacity = lineageVisible ? (phase === 'publication' ? .46 : .22) : 0);
    ring.userData.targetOpacity = detail.verified ? .6 : 0;
    canvas.dataset.lineageEdges = lineageVisible ? '5' : '0';
    if (reducedMotion.matches) renderFrame(performance.now());
  }

  function updateLine(line) {
    const from = nodes[line.userData.from].position;
    const to = nodes[line.userData.to].position;
    const positions = line.geometry.attributes.position;
    positions.setXYZ(0, from.x, from.y, from.z);
    positions.setXYZ(1, to.x, to.y, to.z);
    positions.needsUpdate = true;
    line.material.opacity += (line.userData.targetOpacity - line.material.opacity) * .09;
  }

  function renderFrame(now) {
    const elapsed = (now - startTime) / 1000;
    const easing = reducedMotion.matches ? 1 : .065;
    if (!reducedMotion.matches) {
      fieldSeeds.forEach((seed, index) => {
        fieldPositions[index * 3] = seed[0] + Math.sin(elapsed * .12 + index) * .12;
        fieldPositions[index * 3 + 1] = seed[1] + Math.cos(elapsed * .1 + index * .7) * .1;
      });
      fieldGeometry.attributes.position.needsUpdate = true;
    }
    nodes.forEach(node => {
      node.position.lerp(node.userData.target, easing);
      node.material.opacity += (node.userData.targetOpacity - node.material.opacity) * easing;
    });
    [...planningLines, ...lineageLines].forEach(updateLine);
    ring.position.copy(nodes[9].position);
    ring.material.opacity += (ring.userData.targetOpacity - ring.material.opacity) * easing;
    const pulse = visual.verified && !reducedMotion.matches ? 1 + Math.sin(elapsed * 2.2) * .08 : 1;
    ring.scale.setScalar(pulse);
    const baseX = cameraFocus[visual.scene] ?? 0;
    camera.position.x += (baseX + pointerX * .2 - camera.position.x) * easing;
    camera.position.y += (-pointerY * .12 - camera.position.y) * easing;
    camera.lookAt(camera.position.x * .18, 0, 0);
    renderer.render(scene, camera);
    if (!reducedMotion.matches && !document.hidden) frame = requestAnimationFrame(renderFrame);
  }

  function resize() {
    const width = innerWidth;
    const height = innerHeight;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    if (reducedMotion.matches) renderFrame(performance.now());
  }

  addEventListener('resize', resize);
  addEventListener('pointermove', event => {
    if (reducedMotion.matches) return;
    pointerX = event.clientX / innerWidth * 2 - 1;
    pointerY = event.clientY / innerHeight * 2 - 1;
  }, {passive: true});
  addEventListener('reglineage:state', event => applyVisual(event.detail));
  document.addEventListener('visibilitychange', () => {
    cancelAnimationFrame(frame);
    if (!document.hidden && !reducedMotion.matches) frame = requestAnimationFrame(renderFrame);
  });
  reducedMotion.addEventListener('change', () => {
    cancelAnimationFrame(frame);
    if (reducedMotion.matches) renderFrame(performance.now());
    else frame = requestAnimationFrame(renderFrame);
  });

  resize();
  applyVisual(visual);
  canvas.classList.add('is-ready');
  if (!reducedMotion.matches) frame = requestAnimationFrame(renderFrame);
}
