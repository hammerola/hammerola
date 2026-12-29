// The grain of a part's surface: the noise of viewer/src/rendering/grain.ts,
// read by the path tracer as a bump of the shading normal.
//
// The viewer takes the slope of the noise from the pixels beside; a traced ray
// has none, so the slope here is the noise's own derivative.

import { cameraViewMatrix, float, modelNormalMatrix, normalView, positionLocal, vec3, vec4, wgslFn } from 'three/tsl';

/** How much longer than wide the streaks of a brushed surface are. */
const BRUSH_STRETCH = 40;

const hash = wgslFn(/* wgsl */`
fn grainHash( cell: vec3f ) -> vec3f {
  var p = fract( cell * vec3f( 0.1031, 0.1030, 0.0973 ) );
  p += dot( p, p.yxz + 33.33 );
  return fract( ( p.xxy + p.yxx ) * p.zyx ) * 2.0 - 1.0;
}`);

/** The gradient of the noise at `p`: with u the fade of the place in its cell,
 *  the gradients of the eight corners blended by u, and the values the corners
 *  give there blended by the slope of u. */
const slope = wgslFn(/* wgsl */`
fn grainSlope( p: vec3f ) -> vec3f {
  let cell = floor( p );
  let f = fract( p );
  let u = f * f * f * ( f * ( f * 6.0 - 15.0 ) + 10.0 );
  let du = 30.0 * f * f * ( f * ( f - 2.0 ) + 1.0 );
  var result = vec3f( 0.0 );
  for ( var i = 0u; i < 8u; i ++ ) {
    let corner = vec3f( f32( i & 1u ), f32( ( i >> 1u ) & 1u ), f32( i >> 2u ) );
    let gradient = grainHash( cell + corner );
    let weight = mix( 1.0 - u, u, corner );
    let value = dot( gradient, f - corner );
    result += gradient * weight.x * weight.y * weight.z
      + value * du * ( corner * 2.0 - 1.0 ) * vec3f( weight.y * weight.z, weight.x * weight.z, weight.x * weight.y );
  }
  return result;
}`, [hash]);

/**
 * A `normalNode` for `grain` on a part of size `size` ([x, y, z] in its own
 * frame): the normal leant against the slope of the relief. The streaks of a
 * brushed surface run along the part's longest side.
 */
export function grainNormal(grain, size) {
  const long = grain.type === 'brushed' ? size.indexOf(Math.max(...size)) : -1;
  const frequency = vec3(...size.map((_, axis) => 1 / (grain.size * (axis === long ? BRUSH_STRETCH : 1))));
  const local = slope({ p: positionLocal.mul(frequency) }).mul(frequency).mul(float(grain.depth));
  const lean = cameraViewMatrix.mul(vec4(modelNormalMatrix.mul(local), 0)).xyz;
  return normalView.sub(lean).add(normalView.mul(lean.dot(normalView))).normalize();
}
