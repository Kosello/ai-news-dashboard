// Living nebula background — custom GLSL shader.
// Deep blue/purple, flowing organic noise, slow breathing dim/bright cycles.

export const nebulaVertex = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`

export const nebulaFragment = /* glsl */ `
  uniform float uTime;
  uniform vec2 uResolution;
  varying vec2 vUv;

  // Simplex noise (Ashima Arts / Stefan Gustavson)
  vec3 mod289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
  vec4 mod289(vec4 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
  vec4 permute(vec4 x) { return mod289(((x * 34.0) + 1.0) * x); }
  vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }

  float snoise(vec3 v) {
    const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
    const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
    vec3 i = floor(v + dot(v, C.yyy));
    vec3 x0 = v - i + dot(i, C.xxx);
    vec3 g = step(x0.yzx, x0.xyz);
    vec3 l = 1.0 - g;
    vec3 i1 = min(g.xyz, l.zxy);
    vec3 i2 = max(g.xyz, l.zxy);
    vec3 x1 = x0 - i1 + C.xxx;
    vec3 x2 = x0 - i2 + C.yyy;
    vec3 x3 = x0 - D.yyy;
    i = mod289(i);
    vec4 p = permute(permute(permute(
        i.z + vec4(0.0, i1.z, i2.z, 1.0))
      + i.y + vec4(0.0, i1.y, i2.y, 1.0))
      + i.x + vec4(0.0, i1.x, i2.x, 1.0));
    float n_ = 0.142857142857;
    vec3 ns = n_ * D.wyz - D.xzx;
    vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
    vec4 x_ = floor(j * ns.z);
    vec4 y_ = floor(j - 7.0 * x_);
    vec4 x = x_ * ns.x + ns.yyyy;
    vec4 y = y_ * ns.x + ns.yyyy;
    vec4 h = 1.0 - abs(x) - abs(y);
    vec4 b0 = vec4(x.xy, y.xy);
    vec4 b1 = vec4(x.zw, y.zw);
    vec4 s0 = floor(b0) * 2.0 + 1.0;
    vec4 s1 = floor(b1) * 2.0 + 1.0;
    vec4 sh = -step(h, vec4(0.0));
    vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
    vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
    vec3 p0 = vec3(a0.xy, h.x);
    vec3 p1 = vec3(a0.zw, h.y);
    vec3 p2 = vec3(a1.xy, h.z);
    vec3 p3 = vec3(a1.zw, h.w);
    vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
    p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
    vec4 m = max(0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
    m = m * m;
    return 42.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
  }

  float fbm(vec3 p) {
    float f = 0.0;
    f += 0.5000 * snoise(p);
    f += 0.2500 * snoise(p * 2.02);
    f += 0.1250 * snoise(p * 4.04);
    f += 0.0625 * snoise(p * 8.08);
    return f;
  }

  void main() {
    vec2 uv = vUv;
    float aspect = uResolution.x / uResolution.y;
    vec2 p = vec2(uv.x * aspect, uv.y);

    float t = uTime * 0.018;

    // Domain-warped layers make the void move like living matter rather than a flat cloud.
    vec2 warp = vec2(
      fbm(vec3(p * 0.72 + vec2(1.7, -0.8), t)),
      fbm(vec3(p * 0.76 + vec2(-2.1, 1.3), -t * 0.84))
    );
    vec2 warpedP = p + warp * 0.23;
    float n1 = fbm(vec3(warpedP * 1.35, t));
    float n2 = fbm(vec3(warpedP * 2.75 - 2.0, t * 1.32 + 5.0));
    float veinNoise = abs(snoise(vec3(warpedP * 4.2, t * 2.1)));
    float veins = 1.0 - smoothstep(0.025, 0.18, veinNoise);
    float softMass = smoothstep(-0.18, 0.62, n1 + n2 * 0.34);

    vec3 deepBlue = vec3(0.008, 0.012, 0.050);
    vec3 blue = vec3(0.028, 0.095, 0.255);
    vec3 purple = vec3(0.135, 0.045, 0.300);
    vec3 violet = vec3(0.330, 0.085, 0.480);
    vec3 synapse = vec3(0.08, 0.36, 0.58);

    vec3 col = mix(deepBlue, blue, softMass * 0.72);
    col = mix(col, purple, smoothstep(0.08, 0.72, n2) * 0.62);
    col = mix(col, violet, smoothstep(0.42, 0.92, n1 * n2 * 1.7) * 0.48);
    col += synapse * veins * (0.045 + softMass * 0.12);

    // Two very slow breathing cycles avoid a mechanical loop.
    float breath = 0.80 + 0.12 * sin(uTime * 0.052) + 0.08 * sin(uTime * 0.019 + 2.4);
    col *= breath;

    // Dark void at the edges, with a faint off-centre pool of depth.
    float d = distance(uv, vec2(0.51, 0.47));
    col *= smoothstep(0.93, 0.30, d);
    col += blue * 0.055 * smoothstep(0.72, 0.05, distance(uv, vec2(0.36, 0.57)));

    float grain = fract(sin(dot((uv + uTime * 0.0002) * uResolution.xy, vec2(12.9898, 78.233))) * 43758.5453);
    col += (grain - 0.5) * 0.012;

    gl_FragColor = vec4(col, 1.0);
  }
`
