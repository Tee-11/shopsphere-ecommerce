import * as THREE from "three";
import { OrbitControls } from "https://cdn.jsdelivr.net/npm/three@0.164.1/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "https://cdn.jsdelivr.net/npm/three@0.164.1/examples/jsm/loaders/GLTFLoader.js";

const stage = document.querySelector("#tryon-stage");
if (stage) {
  const status = document.querySelector("#tryon-status");
  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#e9ebe4");
  const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 100);
  camera.position.set(0, 1.35, 4.8);
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.1;
  stage.appendChild(renderer.domElement);

  scene.add(new THREE.HemisphereLight(0xffffff, 0x777766, 2));
  const keyLight = new THREE.DirectionalLight(0xffffff, 2.2);
  keyLight.position.set(3, 5, 4);
  scene.add(keyLight);
  const fillLight = new THREE.DirectionalLight(0xffffff, 0.8);
  fillLight.position.set(-4, 2, -3);
  scene.add(fillLight);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 1.05, 0);
  controls.enableDamping = true;
  controls.minDistance = 2.4;
  controls.maxDistance = 7;
  controls.maxPolarAngle = Math.PI * 0.88;

  const floor = new THREE.Mesh(
    new THREE.CircleGeometry(2.5, 64),
    new THREE.MeshStandardMaterial({ color: 0xd7dacf, roughness: 1 })
  );
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -0.035;
  scene.add(floor);

  const mannequinType = stage.dataset.modelType || "adult_male";
  const baby = mannequinType === "baby";
  const female = mannequinType === "adult_female";
  const scale = baby ? 0.62 : 1;
  const mannequin = new THREE.Group();
  const skin = new THREE.MeshStandardMaterial({ color: 0xc9b8a4, roughness: 0.78 });
  const sphere = (x, y, z, sx, sy, sz) => {
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(1, 24, 18), skin);
    mesh.position.set(x, y, z);
    mesh.scale.set(sx, sy, sz);
    mannequin.add(mesh);
  };
  const limb = (startPoint, endPoint, radiusStart, radiusEnd) => {
    const start = new THREE.Vector3(...startPoint);
    const end = new THREE.Vector3(...endPoint);
    const direction = new THREE.Vector3().subVectors(end, start);
    const mesh = new THREE.Mesh(
      new THREE.CylinderGeometry(radiusEnd, radiusStart, direction.length(), 18),
      skin
    );
    mesh.position.copy(start).add(end).multiplyScalar(0.5);
    mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.normalize());
    mannequin.add(mesh);
  };

  const shoulder = (female ? 0.31 : 0.36) * scale;
  const hip = (female ? 0.32 : 0.27) * scale;
  sphere(0, 1.55 * scale, 0, shoulder, 0.34 * scale, 0.19 * scale);
  sphere(0, 1.15 * scale, 0, hip, 0.28 * scale, 0.18 * scale);
  sphere(0, 1.92 * scale, 0, 0.19 * scale, 0.24 * scale, 0.19 * scale);
  sphere(0, 2.22 * scale, 0, 0.16 * scale, 0.2 * scale, 0.16 * scale);
  limb([-0.34 * scale, 1.68 * scale, 0], [-0.48 * scale, 1.12 * scale, 0], 0.105 * scale, 0.075 * scale);
  limb([0.34 * scale, 1.68 * scale, 0], [0.48 * scale, 1.12 * scale, 0], 0.105 * scale, 0.075 * scale);
  sphere(-0.48 * scale, 1.05 * scale, 0, 0.09 * scale, 0.11 * scale, 0.09 * scale);
  sphere(0.48 * scale, 1.05 * scale, 0, 0.09 * scale, 0.11 * scale, 0.09 * scale);
  limb([-0.17 * scale, 1.0 * scale, 0], [-0.18 * scale, 0.48 * scale, 0], 0.14 * scale, 0.09 * scale);
  limb([0.17 * scale, 1.0 * scale, 0], [0.18 * scale, 0.48 * scale, 0], 0.14 * scale, 0.09 * scale);
  sphere(-0.18 * scale, 0.16 * scale, 0.06 * scale, 0.13 * scale, 0.09 * scale, 0.24 * scale);
  sphere(0.18 * scale, 0.16 * scale, 0.06 * scale, 0.13 * scale, 0.09 * scale, 0.24 * scale);
  if (baby) {
    sphere(0, 1.12 * scale, 0, 0.35 * scale, 0.36 * scale, 0.27 * scale);
    sphere(0, 1.78 * scale, 0, 0.23 * scale, 0.24 * scale, 0.22 * scale);
  }
  scene.add(mannequin);

  let garment = null;
  const loader = new GLTFLoader();
  loader.load(
    stage.dataset.modelUrl,
    (gltf) => {
      garment = gltf.scene;
      garment.traverse((node) => {
        if (!node.isMesh) return;
        node.castShadow = true;
        node.material = Array.isArray(node.material)
          ? node.material.map((material) => material.clone())
          : node.material.clone();
      });
      scene.add(garment);
      status.textContent = "3D clothing loaded. Drag to rotate and scroll to zoom.";
    },
    undefined,
    (error) => {
      console.error("ShopSphere 3D model failed to load:", error);
      status.textContent = "The garment model could not load. Check its public HTTPS URL, GLB/GLTF format and cross-origin access settings.";
    }
  );

  document.querySelector("#tryon-colour")?.addEventListener("input", (event) => {
    if (!garment) return;
    const colour = new THREE.Color(event.target.value);
    garment.traverse((node) => {
      if (!node.isMesh) return;
      const materials = Array.isArray(node.material) ? node.material : [node.material];
      materials.forEach((material) => {
        if (material.color) material.color.set(colour);
      });
    });
  });

  document.querySelector("#tryon-reset")?.addEventListener("click", () => {
    camera.position.set(0, 1.35, 4.8);
    controls.target.set(0, 1.05, 0);
    controls.update();
  });

  const resize = () => {
    const width = Math.max(stage.clientWidth, 1);
    const height = Math.max(stage.clientHeight, 1);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height);
  };
  new ResizeObserver(resize).observe(stage);
  resize();

  const animate = () => {
    controls.update();
    renderer.render(scene, camera);
    requestAnimationFrame(animate);
  };
  animate();
}