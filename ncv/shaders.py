


# ----------------------------------------------------------------------------- GLSL
VS = """#version 430 core
void main(){
    vec2 p[3] = vec2[3](vec2(-1.0,-1.0), vec2(3.0,-1.0), vec2(-1.0,3.0));
    gl_Position = vec4(p[gl_VertexID], 0.0, 1.0);
}
"""


# Pass 0: trường dịch chuyển noise 4D (+ xoay) tính trên lưới thô G x G (~3px/ô) -> rẻ hơn ~9 lần so với tính cho từng hạt
PF_HEAD = """#version 430 core
layout(location = 0) out vec4 frag;
uniform ivec2 screen;
uniform float gridScale;
uniform float time;
uniform float finalAudio;
uniform float octaveMultiplier;
uniform float octaveScale;
uniform int complexity;
uniform float fScale;
uniform float gamma;
uniform float minVal;
uniform float maxVal;
uniform float offsetVal;
uniform float noiseMultiplier;
uniform int isRadial;
uniform vec3 displace;
uniform vec3 flow;
uniform float flowEvolution;
uniform float sphereRadius;
uniform float rotAngle;
uniform int rotAxis;
"""


PF_MAIN = """
float octaveNoise(vec4 p, vec4 fl)
{
    float total = 0.0, frequency = 1.0, amplitude = 1.0, value = 0.0;
    for (int i = 0; i < complexity; i++) {
        value += cnoise((p + fl * time) * frequency) * amplitude;
        total += amplitude;
        amplitude *= octaveMultiplier;
        frequency *= octaveScale;
    }
    return value / total;
}

float fbm3(vec4 p, float disp, vec4 fl)
{
    float oN = abs(finalAudio) > 1e-5 ? finalAudio * octaveNoise(fScale * (p - vec4(960.0, 540.0, 0.0, 0.0)) / float(screen.x), fl) : 0.0;
    oN = clamp(oN, minVal, maxVal);
    if (oN >= 0.0) oN = pow(oN, gamma);
    else oN = -pow(-oN, gamma);
    return disp * (offsetVal + noiseMultiplier * oN);
}

void main()
{
    vec3 pc = vec3(gl_FragCoord.xy * gridScale, 0.0);
    vec3 center = vec3(vec2(screen) / 2.0, 0.0);
    // tự xoay: chiếu lưới lên bán cầu trước, xoay quanh trục X/Y/Z, lấy mẫu noise tại điểm đã xoay
    vec3 n = (pc - center) / sphereRadius;
    float rr = length(n.xy);
    if (rr > 1.0) n.xy /= rr;
    n.z = sqrt(max(1.0 - dot(n.xy, n.xy), 0.0));
    float cs = cos(rotAngle), sn = sin(rotAngle);
    vec3 rn;
    if (rotAxis == 0)      rn = vec3(n.x, n.y * cs - n.z * sn, n.y * sn + n.z * cs);
    else if (rotAxis == 1) rn = vec3(n.x * cs + n.z * sn, n.y, n.z * cs - n.x * sn);
    else                   rn = vec3(n.x * cs - n.y * sn, n.x * sn + n.y * cs, n.z);
    vec4 old = vec4(center + rn * sphereRadius, 0.0);
    if (isRadial == 0)
        frag = vec4(fbm3(old.xyzw, displace.x, vec4(flow.x, flow.y, flow.z, flowEvolution)),
                    fbm3(old.yzxw, displace.y, vec4(flow.y, flow.z, flow.x, flowEvolution)),
                    fbm3(old.zxyw, displace.z, vec4(flow.z, flow.x, flow.y, flowEvolution)), 0.0);
    else
        frag = vec4(fbm3(old, displace.x, vec4(flow, flowEvolution)), 0.0, 0.0, 0.0);
}
"""


# Pass 1: mỗi pixel = 1 hạt, đọc dịch chuyển từ trường noise, cộng dồn "depth" vào uimage2D
P1_HEAD = """#version 430 core
layout(binding = 5, r32ui) coherent uniform uimage2D depthImage;
layout(location = 0) out vec4 frag;
uniform ivec2 screen;
uniform sampler2D field;
uniform float audioRadius;
uniform int spaces;
uniform int particleSize;
uniform float radiusAudioMultiplier;
uniform int isRadial;
uniform float sphereRadius;
uniform float feather;
uniform float antiAlias;
uniform float zoom;
uniform float rimDent;
"""


P1_MAIN = """
void main()
{
    frag = vec4(0.0);
    if (any(notEqual(ivec2(mod(gl_FragCoord.xy, float(spaces))), ivec2(0)))) discard;

    vec3 pc = vec3(gl_FragCoord.xy, 0.0);
    vec3 center = vec3(vec2(screen) / 2.0, 0.0);
    vec3 pc0 = pc;
    vec3 f = texture(field, gl_FragCoord.xy / vec2(screen)).xyz;
    if (isRadial == 0) pc += f;
    else pc += f.x * normalize(pc - center + vec3(1e-4));

    float blurSize = antiAlias / float(screen.y);
    float radius = sphereRadius + radiusAudioMultiplier * abs(audioRadius);
    radius = min(radius, float(screen.x) + blurSize);

    vec3 dv = pc - center;
    float dl = length(dv);
    // viền đi theo chính chuyển động của hạt: bị noise kéo vào thì viền lõm, kéo ra thì viền lồi cả mảng (có giới hạn mềm)
    float dr = length(dv.xy) - length(pc0.xy - center.xy);
    float tr = rimDent * dr;
    float Lb = 0.10 * radius;   // viền lồi tối đa
    float Ld = 0.45 * radius;   // viền lõm tối đa
    tr = tr >= 0.0 ? Lb * tanh(tr / Lb) : -Ld * tanh(-tr / Ld);
    float rl = radius + tr;     // bán kính viền cục bộ
    vec3 dir = dv / max(dl, 1e-6);
    if (dl > rl) {
        // mảng nhỏ nhô ra khỏi viền: kìm hãm mềm (không gập lại), tối đa Lp
        float Lp = 0.05 * radius;
        pc = center + dir * (rl + Lp * tanh((dl - rl) / Lp));
    } else {
        float diff = rl - dl;
        diff *= clamp(smoothstep(0.0, feather * rl, diff) + blurSize, blurSize, 1.0 + blurSize);
        pc += diff * dir;
    }

    ivec2 cI = ivec2(center.xy);
    vec2 rel = (pc.xy - center.xy) * zoom;  // zoom < 1: thu nhỏ toàn bộ cảnh (padding)
    for (int i = -particleSize; i <= particleSize; i++)
        for (int j = -particleSize; j <= particleSize; j++) {
            float d = length(vec2(i, j));
            d = 1.0 - smoothstep(0.0, float(particleSize), d);
            d *= float(particleSize);
            uint du = uint(d);
            if (du != 0u) {  // bỏ atomic vô ích (cỡ hạt 1 tiết kiệm 8/9 atomic)
                ivec2 fc = ivec2(floor(vec2(cI) + (rel + vec2(i, j)) * 0.5));
                imageAtomicAdd(depthImage, fc, du);
            }
        }
}
"""


# Pass 2: đọc depth -> màu (đồng thời reset depth về 0)
P2 = """#version 430 core
layout(binding = 5, r32ui) coherent uniform uimage2D depthImage;
layout(location = 0) out vec4 fragment;
uniform vec3 color;
uniform float opacity;
uniform float colorAdd;
uniform int particleSize;
uniform float densityComp;
void main()
{
    uint depth = imageAtomicExchange(depthImage, ivec2(gl_FragCoord.xy), 0u);
    if (depth != 0u) {
        float dn = float(depth) / float(particleSize) * densityComp;
        float k = max(pow(dn, colorAdd) - colorAdd, 0.0) * (1.0 - pow(1.0 - opacity, dn));
        fragment = vec4(color, 1.0) * k;
    } else fragment = vec4(0.0);
}
"""


# Pass 3: glow
# Pass 3a/3b: blur Gauss tách rời (ngang rồi dọc) ở độ phân giải R/2, đọc từ mức mipmap phù hợp -> mượt, không vuông vức
PG = """#version 430 core
layout(location = 0) out vec4 fragment;
uniform sampler2D src;
uniform vec2 dir;
uniform float lod;
uniform float tapStep;   // khoảng cách giữa các mẫu (pixel ở độ phân giải đầy đủ)
uniform float sigma;     // độ lệch chuẩn (pixel ở độ phân giải đầy đủ)
uniform float fullSize;
uniform float outSize;
void main()
{
    vec2 uv = gl_FragCoord.xy / outSize;
    vec4 acc = vec4(0.0);
    float wsum = 0.0;
    for (int i = -6; i <= 6; i++) {
        float x = float(i) * tapStep;
        float tp = float(i) / 7.0;  // cửa sổ làm mượt rìa kernel: không để lại vòng tròn cứng quanh điểm sáng
        float w = exp(-x * x / (2.0 * sigma * sigma)) * (1.0 - tp * tp) * (1.0 - tp * tp);
        acc += w * textureLod(src, uv + dir * (x / fullSize), lod);
        wsum += w;
    }
    fragment = acc / wsum;
}
"""


P3 = """#version 430 core
layout(location = 0) out vec4 fragment;
uniform ivec2 screen;
uniform sampler2D prev;
uniform sampler2D blurTex;
uniform float blurRes;
uniform float glowSize;
uniform float glowIntensity;
uniform vec3 glowColor;
float glow(float value, float strength, float dist) { return dist + dist / pow(value, strength); }
// phép nội suy bicubic (B-spline) bằng 4 lần lấy mẫu tuyến tính -> không còn đường bậc thang khi phóng R/2 -> R
vec4 cubic(sampler2D t, vec2 uv, float size)
{
    vec2 c = uv * size - 0.5;
    vec2 i = floor(c);
    vec2 f = c - i;
    vec2 w0 = (1.0 - f) * (1.0 - f) * (1.0 - f) / 6.0;
    vec2 w1 = (3.0 * f * f * f - 6.0 * f * f + 4.0) / 6.0;
    vec2 w2 = (-3.0 * f * f * f + 3.0 * f * f + 3.0 * f + 1.0) / 6.0;
    vec2 w3 = f * f * f / 6.0;
    vec2 g0 = w0 + w1, g1 = w2 + w3;
    vec2 p0 = (i - 0.5 + w1 / g0) / size;
    vec2 p1 = (i + 1.5 + w3 / g1) / size;
    return g0.y * (g0.x * texture(t, vec2(p0.x, p0.y)) + g1.x * texture(t, vec2(p1.x, p0.y)))
         + g1.y * (g0.x * texture(t, vec2(p0.x, p1.y)) + g1.x * texture(t, vec2(p1.x, p1.y)));
}
void main()
{
    vec2 uv = gl_FragCoord.xy / vec2(screen);
    vec4 prevColor = texture(prev, uv);
    vec4 Color = prevColor;
    if (glowSize >= 0.75) Color = cubic(blurTex, uv, blurRes);
    // vùng màu càng dày (alpha càng cao) thì glow xung quanh càng sáng
    fragment.xyz = glowColor * glowIntensity * Color.w;
    if (prevColor.w != 0.0) fragment.xyz += prevColor.xyz;
    fragment.xyz *= glow(max(length(fragment.xyz), 1e-5), 0.5, 0.92);
    fragment.w = mix(Color.w, prevColor.w, 0.5);
}
"""


# Pass 4: đặt lên nền, vẽ ra cửa sổ (vuông, giữ tỉ lệ)
# Nền ảnh (vẽ cả cửa sổ, phủ kiểu "cover"): ảnh -> (ám màu/ám tối khi đập, nếu chỉ có ảnh) -> lớp màu nền trong suốt
PB = """#version 430 core
layout(location = 0) out vec4 o;
uniform sampler2D img;
uniform vec2 win;
uniform vec2 origin;   // góc dưới-trái vùng nội dung (khi có letterbox)
uniform float imgAspect;
uniform vec3 C;        // màu lớp màu nền
uniform float oc;      // opacity lớp màu nền (0 = không dùng lớp màu)
uniform vec3 W;        // màu ám (trắng hoặc đồng bộ màu nền) - chế độ light khi chỉ có ảnh
uniform float washA;   // độ trong suốt của lớp ám
uniform float darkF;   // hệ số tối ảnh - chế độ dark khi chỉ có ảnh
void main()
{
    vec2 uv = (gl_FragCoord.xy - origin) / win;
    float wa = win.x / win.y;
    vec2 sc = wa > imgAspect ? vec2(1.0, imgAspect / wa) : vec2(wa / imgAspect, 1.0);
    vec3 B = texture(img, (uv - 0.5) * sc + 0.5).rgb;
    B = mix(B, W, washA);
    B *= darkF;
    B = mix(B, C, oc);
    o = vec4(B, 1.0);
}
"""


# Logo: vẽ mask (trắng = đặc) bằng màu trắng/đen, kèm bóng đổ mờ (mip) ngược màu để tách khỏi nền
PL = """#version 430 core
layout(location = 0) out vec4 o;
uniform sampler2D mask;
uniform vec4 rect;      // x, y, rộng, cao của logo trong cửa sổ (pixel)
uniform vec3 col;
uniform vec3 shCol;
uniform float shadowAmt;
uniform vec2 shOff;
uniform float shLod;
uniform vec2 texSize;   // kích thước mask (texel)
uniform float glowAmt;  // > 0: bóng tỏa tứ phía (viewport được nới ra quanh logo)
uniform float glowPx;   // bán kính tỏa (pixel)
uniform float glowLod;
uniform float outlineAmt;  // > 0: viền ~1px bám hình logo, màu nghịch đảo
float inside(vec2 u) { return (u.x >= 0.0 && u.x <= 1.0 && u.y >= 0.0 && u.y <= 1.0) ? 1.0 : 0.0; }
void main()
{
    vec2 uv = (gl_FragCoord.xy - rect.xy) / rect.zw;
    float v = inside(uv) * texture(mask, uv).r;
    // Làm sắc viền: khi logo bị phóng to (độ phân giải mask thấp hơn màn hình), nội suy làm viền mờ -> đặt lại ngưỡng 50% với
    // độ rộng chuyển tiếp ~1 pixel màn hình. Khi thu nhỏ thì dùng giá trị mịn để chữ nhỏ không biến mất.
    float mag = max(length(dFdx(uv) * texSize), length(dFdy(uv) * texSize));  // texel nguồn / pixel màn hình
    float w = max(fwidth(v) * 0.7, 0.03);
    float a = mix(smoothstep(0.5 - w, 0.5 + w, v), v, smoothstep(0.8, 1.6, mag));
    float sh = shadowAmt > 0.0 ? inside(uv - shOff) * textureLod(mask, uv - shOff, shLod).r * shadowAmt : 0.0;
    if (glowAmt > 0.0) {
        float g = inside(uv) * textureLod(mask, uv, glowLod).r, ws = 1.0;
        for (int k = 1; k <= 3; k++) {
            float rr = glowPx * float(k) / 3.0, wk = exp(-float(k * k) * 0.45);
            for (int j = 0; j < 12; j++) {
                float ang = 6.2831853 * float(j) / 12.0 + float(k) * 0.5;
                vec2 u2 = uv + vec2(cos(ang), sin(ang)) * rr / rect.zw;
                g += wk * inside(u2) * textureLod(mask, u2, glowLod).r;
                ws += wk;
            }
        }
        sh = clamp(pow(g / ws * 1.5, 1.1), 0.0, 1.0) * glowAmt;
    }
    if (outlineAmt > 0.0) {
        float ol = 0.0;
        for (int j = 0; j < 8; j++) {
            float ang = 6.2831853 * float(j) / 8.0 + 0.3927;
            vec2 u2 = uv + vec2(cos(ang), sin(ang)) / rect.zw;
            ol = max(ol, inside(u2) * smoothstep(0.4, 0.6, texture(mask, u2).r));
        }
        float oa = clamp(ol - a, 0.0, 1.0) * outlineAmt;
        sh = oa + sh * (1.0 - oa);
    }
    o = vec4(col * a + shCol * sh * (1.0 - a), a + sh * (1.0 - a));
}
"""


# Pass 4: đặt quả cầu lên nền (blend premultiplied: c.rgb + nền * (1 - alpha)), vẽ trong ô vuông giữ tỉ lệ
P4 = """#version 430 core
layout(location = 0) out vec4 o;
uniform sampler2D tex;
uniform vec3 geo;
void main()
{
    vec4 c = texture(tex, (gl_FragCoord.xy - geo.xy) / geo.z);
    o = vec4(c.rgb, clamp(c.a, 0.0, 1.0));
}
"""


NOISE = """
vec4 mod289(vec4 x)
{
    return x - floor(x * (1.0 / 289.0)) * 289.0;
}

vec4 permute(vec4 x)
{
    return mod289(((x * 34.0) + 1.0) * x);
}

vec4 taylorInvSqrt(vec4 r)
{
    return 1.79284291400159 - 0.85373472095314 * r;
}

vec4 fade(vec4 t)
{
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0);
}

float cnoise(vec4 P)
{
    vec4 Pi0 = mod289(floor(P));
    vec4 Pi1 = mod289(Pi0 + 1.0);
    vec4 Pf0 = fract(P);
    vec4 Pf1 = Pf0 - 1.0;
    vec4 ix = vec4(Pi0.x, Pi1.x, Pi0.x, Pi1.x);
    vec4 iy = vec4(Pi0.yy, Pi1.yy);
    vec4 iz0 = vec4(Pi0.zzzz);
    vec4 iz1 = vec4(Pi1.zzzz);
    vec4 iw0 = vec4(Pi0.wwww);
    vec4 iw1 = vec4(Pi1.wwww);

    vec4 ixy = permute(permute(ix) + iy);
    vec4 ixy0 = permute(ixy + iz0);
    vec4 ixy1 = permute(ixy + iz1);
    vec4 ixy00 = permute(ixy0 + iw0);
    vec4 ixy01 = permute(ixy0 + iw1);
    vec4 ixy10 = permute(ixy1 + iw0);
    vec4 ixy11 = permute(ixy1 + iw1);

    vec4 gx00 = ixy00 / 7.0;
    vec4 gy00 = floor(gx00) / 7.0;
    vec4 gz00 = floor(gy00) / 6.0;
    gx00 = fract(gx00) - 0.5;
    gy00 = fract(gy00) - 0.5;
    gz00 = fract(gz00) - 0.5;
    vec4 gw00 = vec4(0.75) - abs(gx00) - abs(gy00) - abs(gz00);
    vec4 sw00 = step(gw00, vec4(0.0));
    gx00 -= sw00 * (step(0.0, gx00) - 0.5);
    gy00 -= sw00 * (step(0.0, gy00) - 0.5);

    vec4 gx01 = ixy01 / 7.0;
    vec4 gy01 = floor(gx01) / 7.0;
    vec4 gz01 = floor(gy01) / 6.0;
    gx01 = fract(gx01) - 0.5;
    gy01 = fract(gy01) - 0.5;
    gz01 = fract(gz01) - 0.5;
    vec4 gw01 = vec4(0.75) - abs(gx01) - abs(gy01) - abs(gz01);
    vec4 sw01 = step(gw01, vec4(0.0));
    gx01 -= sw01 * (step(0.0, gx01) - 0.5);
    gy01 -= sw01 * (step(0.0, gy01) - 0.5);

    vec4 gx10 = ixy10 / 7.0;
    vec4 gy10 = floor(gx10) / 7.0;
    vec4 gz10 = floor(gy10) / 6.0;
    gx10 = fract(gx10) - 0.5;
    gy10 = fract(gy10) - 0.5;
    gz10 = fract(gz10) - 0.5;
    vec4 gw10 = vec4(0.75) - abs(gx10) - abs(gy10) - abs(gz10);
    vec4 sw10 = step(gw10, vec4(0.0));
    gx10 -= sw10 * (step(0.0, gx10) - 0.5);
    gy10 -= sw10 * (step(0.0, gy10) - 0.5);

    vec4 gx11 = ixy11 / 7.0;
    vec4 gy11 = floor(gx11) / 7.0;
    vec4 gz11 = floor(gy11) / 6.0;
    gx11 = fract(gx11) - 0.5;
    gy11 = fract(gy11) - 0.5;
    gz11 = fract(gz11) - 0.5;
    vec4 gw11 = vec4(0.75) - abs(gx11) - abs(gy11) - abs(gz11);
    vec4 sw11 = step(gw11, vec4(0.0));
    gx11 -= sw11 * (step(0.0, gx11) - 0.5);
    gy11 -= sw11 * (step(0.0, gy11) - 0.5);

    vec4 g0000 = vec4(gx00.x, gy00.x, gz00.x, gw00.x);
    vec4 g1000 = vec4(gx00.y, gy00.y, gz00.y, gw00.y);
    vec4 g0100 = vec4(gx00.z, gy00.z, gz00.z, gw00.z);
    vec4 g1100 = vec4(gx00.w, gy00.w, gz00.w, gw00.w);
    vec4 g0010 = vec4(gx10.x, gy10.x, gz10.x, gw10.x);
    vec4 g1010 = vec4(gx10.y, gy10.y, gz10.y, gw10.y);
    vec4 g0110 = vec4(gx10.z, gy10.z, gz10.z, gw10.z);
    vec4 g1110 = vec4(gx10.w, gy10.w, gz10.w, gw10.w);
    vec4 g0001 = vec4(gx01.x, gy01.x, gz01.x, gw01.x);
    vec4 g1001 = vec4(gx01.y, gy01.y, gz01.y, gw01.y);
    vec4 g0101 = vec4(gx01.z, gy01.z, gz01.z, gw01.z);
    vec4 g1101 = vec4(gx01.w, gy01.w, gz01.w, gw01.w);
    vec4 g0011 = vec4(gx11.x, gy11.x, gz11.x, gw11.x);
    vec4 g1011 = vec4(gx11.y, gy11.y, gz11.y, gw11.y);
    vec4 g0111 = vec4(gx11.z, gy11.z, gz11.z, gw11.z);
    vec4 g1111 = vec4(gx11.w, gy11.w, gz11.w, gw11.w);

    vec4 norm00 = taylorInvSqrt(vec4(dot(g0000, g0000), dot(g0100, g0100), dot(g1000, g1000), dot(g1100, g1100)));
    g0000 *= norm00.x;
    g0100 *= norm00.y;
    g1000 *= norm00.z;
    g1100 *= norm00.w;

    vec4 norm01 = taylorInvSqrt(vec4(dot(g0001, g0001), dot(g0101, g0101), dot(g1001, g1001), dot(g1101, g1101)));
    g0001 *= norm01.x;
    g0101 *= norm01.y;
    g1001 *= norm01.z;
    g1101 *= norm01.w;

    vec4 norm10 = taylorInvSqrt(vec4(dot(g0010, g0010), dot(g0110, g0110), dot(g1010, g1010), dot(g1110, g1110)));
    g0010 *= norm10.x;
    g0110 *= norm10.y;
    g1010 *= norm10.z;
    g1110 *= norm10.w;

    vec4 norm11 = taylorInvSqrt(vec4(dot(g0011, g0011), dot(g0111, g0111), dot(g1011, g1011), dot(g1111, g1111)));
    g0011 *= norm11.x;
    g0111 *= norm11.y;
    g1011 *= norm11.z;
    g1111 *= norm11.w;

    float n0000 = dot(g0000, Pf0);
    float n1000 = dot(g1000, vec4(Pf1.x, Pf0.yzw));
    float n0100 = dot(g0100, vec4(Pf0.x, Pf1.y, Pf0.zw));
    float n1100 = dot(g1100, vec4(Pf1.xy, Pf0.zw));
    float n0010 = dot(g0010, vec4(Pf0.xy, Pf1.z, Pf0.w));
    float n1010 = dot(g1010, vec4(Pf1.x, Pf0.y, Pf1.z, Pf0.w));
    float n0110 = dot(g0110, vec4(Pf0.x, Pf1.yz, Pf0.w));
    float n1110 = dot(g1110, vec4(Pf1.xyz, Pf0.w));
    float n0001 = dot(g0001, vec4(Pf0.xyz, Pf1.w));
    float n1001 = dot(g1001, vec4(Pf1.x, Pf0.yz, Pf1.w));
    float n0101 = dot(g0101, vec4(Pf0.x, Pf1.y, Pf0.z, Pf1.w));
    float n1101 = dot(g1101, vec4(Pf1.xy, Pf0.z, Pf1.w));
    float n0011 = dot(g0011, vec4(Pf0.xy, Pf1.zw));
    float n1011 = dot(g1011, vec4(Pf1.x, Pf0.y, Pf1.zw));
    float n0111 = dot(g0111, vec4(Pf0.x, Pf1.yzw));
    float n1111 = dot(g1111, Pf1);

    vec4 fade_xyzw = fade(Pf0);
    vec4 n_0w = mix(vec4(n0000, n1000, n0100, n1100), vec4(n0001, n1001, n0101, n1101), fade_xyzw.w);
    vec4 n_1w = mix(vec4(n0010, n1010, n0110, n1110), vec4(n0011, n1011, n0111, n1111), fade_xyzw.w);
    vec4 n_zw = mix(n_0w, n_1w, fade_xyzw.z);
    vec2 n_yzw = mix(n_zw.xy, n_zw.zw, fade_xyzw.y);
    float n_xyzw = mix(n_yzw.x, n_yzw.y, fade_xyzw.x);
    return 2.2 * n_xyzw;
}

"""


P1 = P1_HEAD + P1_MAIN


PF = PF_HEAD + NOISE + PF_MAIN
