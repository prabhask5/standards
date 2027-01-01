#include <metal_stdlib>
using namespace metal;

// The railway: one sun with one shadow, a sky, and nothing but plain colours. The colours are written as they are seen
// (not as light), so that what shines over them adds up as it does on the board.

struct RailCorner { packed_float3 at; uint faces; };
struct RailCell { float4x4 at; float4 own; float4 lamp; };
struct RailStuff { float4 colour; float4 light; };  // colour and how rough · its own light and how much of a metal
struct RailPuff { float4 at; float4 light; };
struct RailAir {
  float4x4 whole, sun;
  float4 eye;      // where it is · the opening's clock
  float4 ahead;    // where it looks · where the mist begins
  float4 middle;   // the sky in the middle of the picture · where the mist is all there is
  float4 across;   // … and how it goes on to the side · the height of the picture in pixels
  float4 up;       // … and upwards · 1: it fades into the page below
  float4 sunWay, sunLight, above, below, mist, skyTop, sky;  // skyTop.w: stars
};

constant uint kArm = 20, kChevron = 21, kLamp = 22, kHead = 14, kSleeper = 25;

static float railBack(float t) {
  float u = saturate(t) - 1;
  return 1 + 2.4 * u * u * u + 1.4 * u * u;
}

static float3 railPlace(RailCorner c, uint stuff, constant RailAir &air, float4x4 m) {
  float3 p = (m * float4(float3(c.at), 1)).xyz;
  if (stuff == kSleeper && air.eye.w < 2600) {
    // one after the other, from the middle out
    float middle = abs(round(p.x / 1.9) * 1.9);
    p.y += (1 - railBack((air.eye.w - 120 - middle * 22) / 260)) * 7;
  }
  return p;
}

struct RailOut {
  float4 at [[position]];
  float3 place;
  float3 normal;
  float3 shade;
  half4 colour [[flat]];
  half4 light [[flat]];
};

vertex RailOut railVertex(uint v [[vertex_id]], uint n [[instance_id]],
                          device const RailCorner *corners [[buffer(0)]],
                          constant RailAir &air [[buffer(1)]],
                          device const RailCell *cells [[buffer(2)]],
                          constant RailStuff *stuffs [[buffer(3)]]) {
  RailCorner c = corners[v];
  device const RailCell &cell = cells[n];
  uint stuff = c.faces >> 24;
  float4x4 m = cell.at;
  float3 p = railPlace(c, stuff, air, m);
  float3 normal = unpack_snorm4x8_to_float(c.faces).xyz;
  RailOut o;
  o.at = air.whole * float4(p, 1);
  o.place = p;
  o.normal = (m * float4(normal, 0)).xyz;
  float4 s = air.sun * float4(p + normalize(o.normal) * .05, 1);
  o.shade = float3(s.x * .5 + .5, .5 - s.y * .5, s.z - .0007);
  RailStuff how = stuffs[stuff];
  if (stuff == kArm) how.colour.rgb = cell.own.rgb;
  if (stuff == kChevron) how.colour.rgb = mix(cell.own.rgb, float3(1), .8);
  if (stuff == kLamp) {
    how.colour.rgb = cell.lamp.rgb * .35;
    how.light.rgb = cell.lamp.rgb * cell.lamp.w;
  }
  if (stuff == kHead && cell.lamp.w < .02) how.light.rgb = 0;
  o.colour = half4(how.colour);
  o.light = half4(how.light);
  return o;
}

vertex float4 railShadow(uint v [[vertex_id]], uint n [[instance_id]],
                         device const RailCorner *corners [[buffer(0)]],
                         constant RailAir &air [[buffer(1)]],
                         device const RailCell *cells [[buffer(2)]]) {
  RailCorner c = corners[v];
  return air.sun * float4(railPlace(c, c.faces >> 24, air, cells[n].at), 1);
}

// the tone curve of film (ACES), and then the curve of a screen
static half3 railTone(float3 c) {
  const float3x3 in = float3x3(float3(.59719, .076, .0284), float3(.35458, .90834, .13383), float3(.04823, .01566, .83777));
  const float3x3 out = float3x3(float3(1.60475, -.10208, -.00327), float3(-.53108, 1.10813, -.07276), float3(-.07367, -.00605, 1.07602));
  float3 a = in * (c * 1.8);
  a = (a * (a + .0245786) - .000090537) / (a * (.983729 * a + .4329510) + .238081);
  return half3(saturate(out * a));
}
static half3 railScreen(half3 c) {
  return select(1.055h * pow(max(c, .0001h), half3(1 / 2.4h)) - .055h, c * 12.92h, c <= .0031308h);
}
static half railFade(float y, constant RailAir &air) {
  return air.up.w < .5 ? 1.0h : half(1 - saturate((y / air.across.w - .52) / .45));
}

fragment half4 railFragment(RailOut in [[stage_in]], constant RailAir &air [[buffer(1)]],
                            depth2d<float> shadows [[texture(0)]]) {
  constexpr sampler soft(filter::linear, address::clamp_to_edge, compare_func::less_equal);
  float3 base = float3(in.colour.rgb), own = float3(in.light.rgb);
  float rough = in.colour.a, metal = in.light.a;
  float3 n = normalize(in.normal), sun = air.sunWay.xyz;
  float3 see = normalize(air.eye.xyz - in.place);
  float nl = saturate(dot(n, sun));
  float lit = 1;
  if (nl > 0 && all(in.shade.xy > .002) && all(in.shade.xy < .998)) {
    float2 one = 1 / float2(shadows.get_width(), shadows.get_height());
    lit = shadows.sample_compare(soft, in.shade.xy + one * float2(-.6, -.6), in.shade.z)
        + shadows.sample_compare(soft, in.shade.xy + one * float2(.6, -.6), in.shade.z)
        + shadows.sample_compare(soft, in.shade.xy + one * float2(-.6, .6), in.shade.z)
        + shadows.sample_compare(soft, in.shade.xy + one * float2(.6, .6), in.shade.z);
    lit *= .25;
  }
  float3 plain = base * (1 - metal);
  float3 light = plain * mix(air.below.rgb, air.above.rgb, n.y * .5 + .5) + own;
  if (nl * lit > 0) {
    float3 h = normalize(see + sun);
    float nv = max(.001, dot(n, see)), nh = saturate(dot(n, h)), vh = saturate(dot(see, h));
    float a = rough * rough, a2 = a * a, d = nh * nh * (a2 - 1) + 1;
    float g = .5 / max(1e-5, nl * sqrt(a2 + (1 - a2) * nv * nv) + nv * sqrt(a2 + (1 - a2) * nl * nl));
    float3 f0 = mix(float3(.04), base, metal);
    float3 f = f0 + (1 - f0) * pow(1 - vh, 5);
    light += (plain + f * (a2 / (d * d) * g)) * air.sunLight.rgb * (nl * lit);
  }
  half3 c = railScreen(railTone(light));
  float far = dot(in.place - air.eye.xyz, air.ahead.xyz);
  c = mix(c, saturate(half3(air.mist.rgb)), half(smoothstep(air.ahead.w, air.middle.w, far)));
  half fade = railFade(in.at.y, air);
  return half4(c * fade, fade);
}

// the sky, behind everything
struct RailSky { float4 at [[position]]; float3 way; };
vertex RailSky railSkyVertex(uint v [[vertex_id]], constant RailAir &air [[buffer(1)]]) {
  float2 p = float2(v == 1 ? 3 : -1, v == 2 ? 3 : -1);
  RailSky o;
  o.at = float4(p, 1, 1);
  o.way = air.middle.xyz + air.across.xyz * p.x + air.up.xyz * p.y;
  return o;
}
static float railHash(float2 p) { return fract(sin(dot(p, float2(127.1, 311.7))) * 43758.5453); }
fragment half4 railSky(RailSky in [[stage_in]], constant RailAir &air [[buffer(1)]]) {
  float3 d = normalize(in.way);
  float y = max(d.y, 0.0);
  float3 c = mix(air.sky.rgb, air.skyTop.rgb, smoothstep(0.0, .5, y));
  if (air.skyTop.w > 0 && y > .06) {
    float2 g = float2(atan2(d.z, d.x) * 60, d.y * 70), i = floor(g);
    float r = railHash(i);
    if (r > .93) {
      float2 f = fract(g) - .5 - (float2(railHash(i + 7), railHash(i + 13)) - .5) * .6;
      c += air.skyTop.w * (1 - smoothstep(0.0, .11, length(f))) * smoothstep(.06, .3, y) * (.4 + r * .5);
    }
  }
  half fade = railFade(in.at.y, air);
  return half4(railScreen(half3(saturate(c))) * fade, fade);
}

// soft lights that face the eye
struct RailPuffOut { float4 at [[position]]; float2 uv; half3 light [[flat]]; };
vertex RailPuffOut railPuffVertex(uint v [[vertex_id]], uint n [[instance_id]],
                                  constant RailAir &air [[buffer(1)]],
                                  device const RailPuff *puffs [[buffer(2)]]) {
  RailPuff p = puffs[n];
  float2 uv = float2(v & 1 ? 1 : -1, v & 2 ? 1 : -1);
  float3 side = normalize(air.across.xyz), up = normalize(air.up.xyz);
  RailPuffOut o;
  o.at = air.whole * float4(p.at.xyz + (side * uv.x + up * uv.y) * p.at.w * .5, 1);
  o.uv = uv;
  o.light = railScreen(railTone(p.light.rgb)) * half(p.light.w);
  return o;
}
fragment half4 railPuffFragment(RailPuffOut in [[stage_in]], constant RailAir &air [[buffer(1)]]) {
  float l = length(in.uv);
  float g = l < .18 ? 1 - .45 * l / .18 : l < .5 ? .55 - .43 * (l - .18) / .32 : max(0.0, .12 * (1 - (l - .5) / .5));
  return half4(in.light * half(g) * railFade(in.at.y, air), 0);
}

// what the lights of a train shine through
struct RailBeamOut { float4 at [[position]]; float way; half4 light [[flat]]; };
vertex RailBeamOut railBeamVertex(uint v [[vertex_id]], uint n [[instance_id]],
                                  device const RailCorner *corners [[buffer(0)]],
                                  constant RailAir &air [[buffer(1)]],
                                  device const RailCell *cells [[buffer(2)]]) {
  float3 p = float3(corners[v].at);
  RailBeamOut o;
  o.at = air.whole * (cells[n].at * float4(p, 1));
  o.way = p.x / 26;
  o.light = half4(cells[n].lamp);
  return o;
}
fragment half4 railBeamFragment(RailBeamOut in [[stage_in]], constant RailAir &air [[buffer(1)]]) {
  float f = saturate(1 - in.way);
  half3 c = railScreen(railTone(float3(in.light.rgb) * f * f)) * in.light.a;
  return half4(c * railFade(in.at.y, air), 0);
}
