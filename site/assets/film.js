// SPDX-License-Identifier: AGPL-3.0-or-later
// The film: seven pieces of glass that are two links, then a chain, then a ledger, then a laptop.
// Plain WebGL2. The glass is ray-marched at a reduced size and writes how far it bends the
// background; a second pass at full size bends the headline, so the type stays sharp.
(() => {
	const canvas = document.getElementById("film-canvas");
	const film = document.getElementById("film");
	const end = document.getElementById("end");
	if (!canvas || !film) return;
	const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
	const gl = canvas.getContext("webgl2", { alpha: false, antialias: false, powerPreference: "high-performance" });
	if (!gl || !gl.getExtension("EXT_color_buffer_float")) return;

	const N = 7;
	const CAM = 4.5;
	const VIEW = 1.6 / CAM; // half the visible height, per unit of distance
	const WALL = 2.2; // the headline is painted on a wall this far behind the glass
	const LINES = ["Many chains.", "One ledger.", "Your machine."];

	const VERT = `#version 300 es
in vec2 a;out vec2 v;void main(){v=a;gl_Position=vec4(a,0,1);}`;

	const GLASS = `#version 300 es
precision highp float;
in vec2 v;
layout(location=0) out vec4 bend;
layout(location=1) out vec4 light;
layout(location=2) out vec4 tint;
uniform float uAspect,uTime,uEtch;uniform vec2 uPtr;
uniform vec4 uPos[${N}];uniform mat3 uRot[${N}];uniform vec4 uBox[${N}];uniform vec3 uTint[${N}];
const float IOR=1.34;
int hit,live;
float piece(int i,vec3 p){
  vec3 q=((p-uPos[i].xyz)*uRot[i])/uPos[i].w;float m=uBox[i].w,link=0.,slab=0.;
  if(m<.999){vec2 l=vec2(max(abs(q.x)-.52,0.),q.z);link=length(vec2(length(l)-.42,q.y))-.155;}
  if(m>.001){vec3 b=abs(q)-uBox[i].xyz+.036;slab=length(max(b,0.))+min(max(b.x,max(b.y,b.z)),0.)-.036;}
  return mix(link,slab,m)*uPos[i].w;
}
// Which pieces can this ray meet at all, and between what distances? Most pixels stop here.
vec2 reach(vec3 ro,vec3 rd){
  vec2 span=vec2(1e3,0.);live=0;
  for(int i=0;i<${N};i++){
    vec3 o=(ro-uPos[i].xyz)*uRot[i],d=1./(rd*uRot[i]);
    vec3 h=uBox[i].w<.001?vec3(1.10,.16,.58):uBox[i].w>.999?uBox[i].xyz:max(uBox[i].xyz,vec3(1.10,.16,.58));
    h*=uPos[i].w;
    vec3 a=(-h-o)*d,b=(h-o)*d,lo=min(a,b),hi=max(a,b);
    float n=max(lo.x,max(lo.y,lo.z)),f=min(hi.x,min(hi.y,hi.z));
    if(n<f&&f>.02){live|=1<<i;span=vec2(min(span.x,max(n,0.)),max(span.y,f));}
  }
  return span;
}
float map(vec3 p){
  float d=1e3;
  // A bit mask, not an index list: writing to an array here crashes Mesa's AMD shader compiler
  for(int i=0;i<${N};i++)if((live&(1<<i))!=0){float e=piece(i,p);if(e<d){d=e;hit=i;}}
  return d;
}
vec3 normalAt(int i,vec3 p){
  vec2 e=vec2(.0012,-.0012);
  return normalize(e.xyy*piece(i,p+e.xyy)+e.yyx*piece(i,p+e.yyx)+e.yxy*piece(i,p+e.yxy)+e.xxx*piece(i,p+e.xxx));
}
// A dark studio: one large cool lamp above, a green strip, a violet strip and a thin horizon line
vec3 studio(vec3 d){
  d.xy+=uPtr*.12;
  vec3 c=vec3(.012,.015,.026);
  c+=vec3(.92,.97,1.)*3.4*smoothstep(.80,.93,dot(d,normalize(vec3(-.35,.86,.36))));
  c+=vec3(.18,.90,.63)*2.4*smoothstep(.62,.95,dot(d,normalize(vec3(-.94,-.12,.30))));
  c+=vec3(.54,.44,1.)*2.6*smoothstep(.66,.95,dot(d,normalize(vec3(.95,.10,.22))));
  c+=vec3(.44,.83,1.)*1.5*smoothstep(.80,.97,dot(d,normalize(vec3(.30,-.88,.34))));
  float line=(d.y-.30+d.x*.22)*17.;
  c+=vec3(1.)*1.7*exp(-line*line)*smoothstep(-.3,.5,d.z);
  return c;
}
void main(){
  vec2 uv=v*vec2(uAspect,1.);
  vec3 ro=vec3(0,0,${CAM.toFixed(1)}),rd=normalize(vec3(uv*${VIEW.toFixed(4)},-1.));
  vec3 sum=vec3(0),through=vec3(1);float cover=0.;
  for(int k=0;k<3;k++){
    vec2 span=reach(ro,rd);
    if(live==0)break;
    float t=max(span.x,.02),d=1.;bool found=false;
    for(int s=0;s<44;s++){
      d=map(ro+rd*t);
      if(d<.0015){found=true;break;}
      t+=d*.96;if(t>span.y)break;
    }
    if(!found)break;
    cover=1.;
    vec3 p=ro+rd*t,n=normalAt(hit,p);int id=hit;
    float f=.04+.62*pow(clamp(1.+dot(rd,n),0.,1.),5.);
    sum+=through*studio(reflect(rd,n))*min(f*1.5,1.);
    // Rows cut into the top of each plate: an account on the left, its amount on the right
    if(uEtch>.01){
      vec3 a=((p-uPos[id].xyz)*uRot[id])/uPos[id].w;vec3 y=n*uRot[id];
      if(abs(y.y)>.9){
        float row=floor(a.z/.15),cell=abs(fract(a.z/.15)-.5);
        float seed=fract(sin(row*17.3+float(id)*7.7)*91.7);
        float left=step(-.93,a.x)*step(a.x,-.62+seed*.42),right=step(.52-seed*.22,a.x)*step(a.x,.93);
        float ink=smoothstep(.20,.13,cell)*step(abs(a.z),.56)*(left*.55+right);
        float wave=.55+.45*sin(uTime*1.6-float(id)*.8-a.z*3.);
        sum+=through*ink*mix(vec3(.62,.80,1.),vec3(.18,.95,.64),right)*uEtch*wave*1.15;
      }
    }
    vec3 in1=refract(rd,n,1./IOR);
    float w=.02;
    for(int s=0;s<20;s++){float e=-piece(id,p+in1*w);if(e<.002&&w>.03)break;w+=max(e,.008);}
    vec3 q=p+in1*w;
    vec3 m=normalize(vec3(piece(id,q+vec3(.0015,0,0))-piece(id,q-vec3(.0015,0,0)),
      piece(id,q+vec3(0,.0015,0))-piece(id,q-vec3(0,.0015,0)),piece(id,q+vec3(0,0,.0015))-piece(id,q-vec3(0,0,.0015))));
    through*=(1.-f)*exp(-w*1.5*(1.-uTint[id]));
    float g=pow(clamp(1.-abs(dot(in1,m)),0.,1.),3.);
    sum+=through*(studio(reflect(in1,-m))*(.10+.55*g)+uTint[id]*uTint[id]*g*mix(.16,.42,uBox[id].w));
    vec3 outd=refract(in1,-m,IOR);
    if(dot(outd,outd)<.01)outd=reflect(in1,-m);
    ro=q+outd*.02;rd=outd;
  }
  vec2 at=uv;float wall=1.;
  if(cover>0.){
    if(rd.z<-.12){
      vec3 h=ro+rd*((-${WALL.toFixed(1)}-ro.z)/rd.z);
      at=h.xy/(${((CAM + WALL) * VIEW).toFixed(4)});
      at=uv+clamp(at-uv,-1.4,1.4);
    }else{at=uv+rd.xy*.8;wall=.6;sum+=through*studio(rd)*.4;}
  }
  bend=vec4(at-uv,wall,cover);
  light=vec4(min(sum,vec3(1.35)),1.);
  tint=vec4(through,1.);
}`;

	const PAINT = `#version 300 es
precision highp float;
in vec2 v;out vec4 o;
uniform sampler2D uBend,uLight,uTintMap,uType,uShot;
uniform float uAspect,uTime,uTypeOn,uShotOn,uCell,uFade,uCalm,uLod;uniform vec4 uLine;uniform vec2 uPtr;
uniform mat3 uLidR;uniform vec4 uLidT;uniform vec2 uLidH;
float n(vec2 p){return sin(p.x*1.3+sin(p.y*1.7+uTime*.11)*1.4)*sin(p.y*1.1-uTime*.07+sin(p.x*.9)*1.2);}
vec3 sky(vec2 p){
  vec2 q=p+.35*vec2(n(p*.9+2.),n(p*.8-uTime*.05));
  float a=exp(-pow((q.y+.52+.24*n(q*1.1))*1.75,2.));
  float b=exp(-pow((q.y-.62-.20*n(q*.9+4.))*1.9,2.));
  float ray=.72+.28*sin(q.x*9.+n(q*2.)*4.+uTime*.12);
  vec3 c=vec3(.0196,.0235,.043);
  c+=vec3(.045,.40,.27)*a*ray*smoothstep(1.5,-1.3,q.x);
  c+=vec3(.05,.25,.42)*a*ray*.8*smoothstep(-.8,1.6,q.x);
  c+=vec3(.21,.15,.52)*b*.72*smoothstep(-1.4,1.3,q.x);
  return c*uCalm;
}
float type(vec2 p,float lod){
  float s=0.;
  for(int k=0;k<3;k++){
    vec2 c=vec2(p.x/uAspect*.5+.5,(p.y-uLine[k])/uCell*.5+.5);
    float seen=smoothstep(1.35,.75,abs(uLine[k]));
    if(c.y>0.&&c.y<1.&&c.x>0.&&c.x<1.)s+=seen*textureLod(uType,vec2(c.x,(float(2-k)+c.y)/3.),lod).r;
  }
  return s*uTypeOn;
}
void main(){
  vec2 uv=v*vec2(uAspect,1.),t=v*.5+.5;
  vec4 b=texture(uBend,t);vec3 l=texture(uLight,t).rgb,k=texture(uTintMap,t).rgb;
  vec2 d=b.xy;float split=min(.03,.012/(length(d)+.001));
  float lod=uLod+min(length(d)*2.5,1.6);
  vec3 ink=vec3(type(uv+d*(1.-split),lod),type(uv+d,lod),type(uv+d*(1.+split),lod));
  vec3 c=mix(sky(uv+d),vec3(.965,.975,1.),ink);
  c*=mix(1.,b.z,b.w)*mix(vec3(1),k,b.w);
  c+=l;
  vec3 glow=textureLod(uLight,t,3.5).rgb*.10+textureLod(uLight,t,5.).rgb*.12;
  c+=glow*(1.-ink*.5);
  if(uShotOn>.001){
    vec3 ro=(vec3(0,0,${CAM.toFixed(1)})-uLidT.xyz)*uLidR/uLidT.w,rd=normalize(vec3(uv*${VIEW.toFixed(4)},-1.))*uLidR;
    float s=(.03-ro.y)/rd.y;vec3 h=ro+rd*s;vec2 e=h.xz/uLidH;
    if(rd.y<0.&&s>0.&&max(abs(e.x),abs(e.y))<1.){
      vec3 shot=texture(uShot,vec2(e.x,-e.y)*.5+.5).rgb;
      vec2 edge=smoothstep(vec2(1.),vec2(.992),abs(e));
      c=mix(c,shot+l*.10*(1.-uFade),uShotOn*edge.x*edge.y);
    }
  }
  c*=mix(1.-.30*dot(v,v)*.5,1.,uFade);
  float g=fract(sin(dot(gl_FragCoord.xy,vec2(12.9898,78.233))+uTime)*43758.5453);
  o=vec4(c+(g-.5)*.014*(1.-uFade),1.);
}`;

	// Smooths the stair steps along the glass edges
	const SMOOTH = `#version 300 es
precision highp float;
in vec2 v;out vec4 o;uniform sampler2D uImg;uniform vec2 uPx;
float y(vec3 c){return dot(c,vec3(.299,.587,.114));}
void main(){
  vec2 t=v*.5+.5;vec3 m=texture(uImg,t).rgb;
  float a=y(texture(uImg,t+vec2(-1,-1)*uPx).rgb),b=y(texture(uImg,t+vec2(1,-1)*uPx).rgb),c=y(texture(uImg,t+vec2(-1,1)*uPx).rgb),d=y(texture(uImg,t+uPx).rgb),e=y(m);
  float lo=min(e,min(min(a,b),min(c,d))),hi=max(e,max(max(a,b),max(c,d)));
  if(hi-lo<max(.028,hi*.10)){o=vec4(m,1.);return;}
  vec2 g=vec2(-((a+b)-(c+d)),(a+c)-(b+d));
  g=clamp(g/(min(abs(g.x),abs(g.y))+max((a+b+c+d)*.03,.008)),-8.,8.)*uPx;
  vec3 p=.5*(texture(uImg,t-g/6.).rgb+texture(uImg,t+g/6.).rgb);
  vec3 q=p*.5+.25*(texture(uImg,t-g*.5).rgb+texture(uImg,t+g*.5).rgb);
  float l=y(q);o=vec4(l<lo||l>hi?p:q,1.);
}`;

	const program = (frag) => {
		const p = gl.createProgram();
		for (const [type, src] of [[gl.VERTEX_SHADER, VERT], [gl.FRAGMENT_SHADER, frag]]) {
			const s = gl.createShader(type);
			gl.shaderSource(s, src);
			gl.compileShader(s);
			gl.attachShader(p, s);
		}
		gl.bindAttribLocation(p, 0, "a");
		gl.linkProgram(p);
		if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) || "shader");
		const at = {};
		return { use: () => gl.useProgram(p), at: (n) => (at[n] ??= gl.getUniformLocation(p, n)) };
	};
	let glass;
	let paint;
	let smooth;
	try {
		glass = program(GLASS);
		paint = program(PAINT);
		smooth = program(SMOOTH);
	} catch (e) {
		console.warn("The 3D scene could not start:", e.message);
		return;
	}
	gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
	gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
	gl.enableVertexAttribArray(0);
	gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

	const texture = (min = gl.LINEAR) => {
		const t = gl.createTexture();
		gl.bindTexture(gl.TEXTURE_2D, t);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, min);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
		return t;
	};
	const layers = [texture(), texture(gl.LINEAR_MIPMAP_LINEAR), texture()];
	const typeMap = texture(gl.LINEAR_MIPMAP_LINEAR);
	const shotMap = texture(gl.LINEAR_MIPMAP_LINEAR);
	gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([8, 10, 18, 255]));
	gl.generateMipmap(gl.TEXTURE_2D);
	const target = gl.createFramebuffer();
	const picture = texture();
	const page = gl.createFramebuffer();
	const sharp = gl.getExtension("EXT_texture_filter_anisotropic");

	// Small maths: quaternions as [x, y, z, w]
	const turn = (x, y, z, a) => {
		const s = Math.sin(a / 2);
		return [x * s, y * s, z * s, Math.cos(a / 2)];
	};
	const mul = (a, b) => [
		a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
		a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
		a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
		a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2],
	];
	const blend = (a, b, t) => {
		const s = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3] < 0 ? -1 : 1;
		const q = a.map((v, i) => v + (b[i] * s - v) * t);
		const l = Math.hypot(...q) || 1;
		return q.map((v) => v / l);
	};
	const spin = (q, [x, y, z]) => {
		const [a, b, c, w] = q;
		const u = 2 * (b * z - c * y);
		const v = 2 * (c * x - a * z);
		const t = 2 * (a * y - b * x);
		return [x + w * u + b * t - c * v, y + w * v + c * u - a * t, z + w * t + a * v - b * u];
	};
	const matrix = (q) => [...spin(q, [1, 0, 0]), ...spin(q, [0, 1, 0]), ...spin(q, [0, 0, 1])];
	const mix = (a, b, t) => a + (b - a) * t;
	const mix3 = (a, b, t) => a.map((v, i) => mix(v, b[i], t));
	const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
	const ease = (a, b, v) => {
		const t = clamp((v - a) / (b - a));
		return t * t * t * (t * (t * 6 - 15) + 10);
	};

	const GREEN = [0.42, 1, 0.8];
	const BLUE = [0.55, 0.88, 1];
	const VIOLET = [0.76, 0.7, 1];
	const AMBER = [1, 0.84, 0.58];
	const CLEAR = [0.93, 0.97, 1];
	const CHAIN = [VIOLET, BLUE, AMBER, GREEN, BLUE, VIOLET, GREEN];
	const PITCH = 1.44;
	const HX = 1.1;
	const HZ = 0.6875;

	let aspect = 1;
	let narrow = false;
	const pointer = { x: 0, y: 0, sx: 0, sy: 0 };

	// Where every piece is at film position f: 0 two links, 1 a chain, 2 a ledger, 3 a laptop, 4 its screen
	const pose = (f, time, intro) => {
		const fit = narrow ? 0.62 : clamp(aspect / 1.55, 0.7, 1.05);
		const side = narrow ? 0 : clamp(aspect - 1, 0, 0.8) * 0.84;
		const chain = ease(0.12, 0.95, f);
		const open = ease(2.35, 3.05, f);
		const push = ease(3.1, 3.95, f);
		const out = [];
		for (let i = 0; i < N; i++) {
			const c = i - 3.5 + 0.5;
			const core = i === 3 || i === 4;
			// Links: the middle two are always there, the others arrive along the same line
			const away = core ? (1 - intro) * 2.4 * (i === 3 ? -1 : 1) : (1 - ease(0, 1, chain * 1.35 - Math.abs(c) * 0.08)) * 5 * Math.sign(c - 0.1);
			const x = (i - mix(3.5, 3, chain)) * PITCH + away;
			const wave = Math.sin(x * 0.55 + time * 0.5) * 0.16 * chain;
			const roll = (i % 2 ? 0.25 : -0.25) * Math.PI + time * 0.22 + f * 2.2 + (1 - intro) * 2.5 * (i === 3 ? -1 : 1);
			const line = mul(turn(0, 1, 0, mix(-0.42, -0.66, chain) + pointer.sx * 0.3), turn(0, 0, 1, mix(0.74, -0.34, chain)));
			const tilt = mul(turn(1, 0, 0, -pointer.sy * 0.25), line);
			const linkS = mix(0.86, 0.66, chain) * fit;
			let p = spin(tilt, [x * linkS, wave, 0]);
			p[0] += side * mix(1, 0.4, chain);
			p[1] += mix(0.1, 0.1, chain);
			let q = mul(tilt, turn(1, 0, 0, roll));
			let s = linkS;

			// Slabs: each link lies down as one plate, bottom first
			const lay = ease(1.12 + i * 0.05, 1.68 + i * 0.05, f);
			const view = mul(turn(1, 0, 0, 0.46 - pointer.sy * 0.18), turn(0, 1, 0, -0.62 + time * 0.05 + pointer.sx * 0.35 + (f - 2) * 0.5));
			const flip = turn(1, 0, 0, i > 2 ? Math.PI : 0);
			const slabS = 0.92 * fit;
			const breathe = 0.235 + 0.012 * Math.sin(time * 0.9 + i * 0.7);
			const slabP = spin(view, [0, (i - 3) * breathe * slabS, 0]);
			slabP[0] += side * 1.15;
			slabP[1] -= narrow ? 0.1 : 0.34;
			p = mix3(p, slabP, lay);
			p[1] += Math.sin(lay * Math.PI) * 0.3 * fit;
			q = blend(q, mul(view, flip), lay);
			s = mix(s, slabS, lay);
			let half = [HX * 0.98, 0.05, HZ];

			// Laptop: three plates become the base, four become the lid, and the lid opens
			if (open > 0) {
				const base = i < 3;
				const sway = mul(turn(1, 0, 0, mix(0.3, 0, push) - pointer.sy * 0.1 * (1 - push)), turn(0, 1, 0, (-0.38 + pointer.sx * 0.25) * (1 - push)));
				const angle = Math.PI - ease(0.35, 1, open) * mix(1.42, Math.PI / 2, push);
				const lidQ = turn(1, 0, 0, angle);
				const arm = spin(lidQ, [0, 0, -HZ]);
				// The camera ends with the screen exactly as wide as the window
				const dist = (HX * 0.965) / (VIEW * aspect);
				const big = narrow ? 0.66 : clamp(aspect / 1.6, 0.66, 1);
				const at = mix3([side * 1.15, -0.86 * big, 0], [0, -HZ - 0.03, CAM - dist + HZ - 0.03], push);
				const scale = mix(big, 1, push);
				const local = base ? [0, -0.05, 0] : [arm[0], arm[1] + 0.03, arm[2] - HZ];
				const pp = spin(sway, local).map((v, k) => v * scale + at[k]);
				p = mix3(p, pp, open);
				q = blend(q, base ? sway : mul(sway, lidQ), open);
				s = mix(s, scale, open);
				half = mix3(half, [HX, base ? 0.042 : 0.03, HZ], open);
			}
			const colour = mix3(mix3(CHAIN[i], CLEAR, core ? 0.35 * (1 - chain) : 0), i === 6 ? GREEN : CLEAR, lay);
			out.push({ p, q, s, m: lay, half, tint: colour });
		}
		return out;
	};

	// The headline, drawn once in the page's own typeface
	let cell = 1;
	let lod = 0;
	const drawType = () => {
		const w = Math.min(4096, Math.round(canvas.clientWidth * Math.min(devicePixelRatio || 1, 2) * 1.25));
		cell = narrow ? 0.8 : 0.62;
		const h = Math.round((w / aspect) * cell);
		lod = Math.max(0, Math.log2(w / canvas.width) - 0.35);
		const c = document.createElement("canvas");
		c.width = w;
		c.height = h * 3;
		const g = c.getContext("2d");
		g.fillStyle = "#000";
		g.fillRect(0, 0, w, h * 3);
		g.fillStyle = "#fff";
		g.textAlign = "center";
		g.textBaseline = "alphabetic";
		LINES.forEach((line, k) => {
			const parts = narrow ? line.split(" ") : [line];
			let size = 400;
			const font = () => {
				g.font = `650 ${size}px Geist, sans-serif`;
				g.letterSpacing = `${-size * 0.062}px`;
			};
			font();
			size *= (w * (narrow ? 0.88 : 0.885)) / Math.max(...parts.map((p) => g.measureText(p).width));
			size = Math.min(size, (h * 0.9) / parts.length);
			font();
			parts.forEach((p, i) => g.fillText(p, w / 2 - size * 0.03, h * k + h / 2 + size * (0.34 + (i - (parts.length - 1) / 2) * 0.92)));
		});
		gl.bindTexture(gl.TEXTURE_2D, typeMap);
		gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
		gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, gl.RED, gl.UNSIGNED_BYTE, c);
		gl.generateMipmap(gl.TEXTURE_2D);
	};
	const loadShot = () => {
		const img = new Image();
		img.onload = () => {
			gl.bindTexture(gl.TEXTURE_2D, shotMap);
			gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
			gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
			if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8);
			gl.generateMipmap(gl.TEXTURE_2D);
		};
		img.src = "assets/shots/home.webp";
	};

	// Size: the page size is fixed by the window; the glass gets smaller if frames run late
	const SCALES = [1, 0.8, 0.62, 0.48, 0.36];
	let step = Math.min(devicePixelRatio || 1, 2) > 1.4 ? 1 : 0;
	let size = [0, 0];
	const resize = () => {
		if (!canvas.clientWidth || !canvas.clientHeight) return;
		const dpr = Math.min(devicePixelRatio || 1, step > 2 ? 1 : 1.5);
		const w = Math.max(2, Math.round(canvas.clientWidth * dpr));
		const h = Math.max(2, Math.round(canvas.clientHeight * dpr));
		const small = [Math.max(2, Math.round((w * SCALES[step]) / Math.max(1, dpr * 0.8))), 0];
		small[1] = Math.max(2, Math.round((small[0] * h) / w));
		if (canvas.width === w && canvas.height === h && size[0] === small[0]) return;
		const shape = `${canvas.clientWidth}x${canvas.clientHeight}`;
		canvas.width = w;
		canvas.height = h;
		aspect = w / h;
		narrow = aspect < 0.95;
		size = small;
		const f = [[gl.RGBA16F, gl.HALF_FLOAT], [gl.RGBA16F, gl.HALF_FLOAT], [gl.RGBA8, gl.UNSIGNED_BYTE]];
		gl.bindFramebuffer(gl.FRAMEBUFFER, target);
		layers.forEach((t, i) => {
			gl.bindTexture(gl.TEXTURE_2D, t);
			gl.texImage2D(gl.TEXTURE_2D, 0, f[i][0], size[0], size[1], 0, gl.RGBA, f[i][1], null);
			gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0 + i, gl.TEXTURE_2D, t, 0);
		});
		gl.drawBuffers([0, 1, 2].map((i) => gl.COLOR_ATTACHMENT0 + i));
		gl.bindTexture(gl.TEXTURE_2D, picture);
		gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
		gl.bindFramebuffer(gl.FRAMEBUFFER, page);
		gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, picture, 0);
		if (canvas.dataset.shape !== shape) {
			canvas.dataset.shape = shape;
			drawType();
		}
	};

	const captions = [...film.querySelectorAll("[data-at]")];
	const rail = film.querySelector(".rail i");
	let f = 0;
	let goal = 0;
	let slot = "film";
	let intro = still ? 1 : 0;
	let before = 0;
	let clock = 6;
	let late = 0;
	let running = false;
	let lost = false;

	const read = () => {
		const box = film.getBoundingClientRect();
		const run = Math.max(1, box.height - innerHeight);
		if (end && end.getBoundingClientRect().top < innerHeight) {
			slot = "end";
			goal = still ? 0 : 1 - clamp(1 - end.getBoundingClientRect().top / innerHeight);
			return true;
		}
		slot = "film";
		goal = still ? 0 : clamp(-box.top / run) * 4;
		return box.bottom > 0;
	};

	const draw = (now) => {
		const dt = Math.min(0.05, (now - before) / 1000 || 0.016);
		before = now;
		if (!still) {
			clock += dt;
			intro = Math.min(1, intro + dt / 1.6);
		}
		const home = document.getElementById(slot === "end" ? "end-stage" : "film-stage");
		if (home && canvas.parentNode !== home) {
			home.prepend(canvas);
			f = goal;
		}
		resize();
		if (!size[0]) return dt;
		f += (goal - f) * (still ? 1 : 1 - Math.exp(-dt * 8));
		pointer.sx += (pointer.x - pointer.sx) * (1 - Math.exp(-dt * 4));
		pointer.sy += (pointer.y - pointer.sy) * (1 - Math.exp(-dt * 4));
		const pieces = pose(f, clock, 1 - (1 - intro) ** 4);

		glass.use();
		gl.bindFramebuffer(gl.FRAMEBUFFER, target);
		gl.viewport(0, 0, size[0], size[1]);
		gl.uniform1f(glass.at("uAspect"), aspect);
		gl.uniform1f(glass.at("uTime"), clock);
		gl.uniform1f(glass.at("uEtch"), ease(1.5, 1.95, f) * (1 - ease(2.35, 2.7, f)));
		gl.uniform2f(glass.at("uPtr"), pointer.sx, pointer.sy);
		gl.uniform4fv(glass.at("uPos"), pieces.flatMap((o) => [...o.p, o.s]));
		gl.uniformMatrix3fv(glass.at("uRot"), false, pieces.flatMap((o) => matrix(o.q)));
		gl.uniform4fv(glass.at("uBox"), pieces.flatMap((o) => [...o.half, o.m]));
		gl.uniform3fv(glass.at("uTint"), pieces.flatMap((o) => o.tint));
		gl.drawArrays(gl.TRIANGLES, 0, 3);

		gl.bindFramebuffer(gl.FRAMEBUFFER, page);
		gl.viewport(0, 0, canvas.width, canvas.height);
		paint.use();
		[...layers, typeMap, shotMap].forEach((t, i) => {
			gl.activeTexture(gl.TEXTURE0 + i);
			gl.bindTexture(gl.TEXTURE_2D, t);
			if (i === 1) gl.generateMipmap(gl.TEXTURE_2D);
		});
		gl.activeTexture(gl.TEXTURE0);
		["uBend", "uLight", "uTintMap", "uType", "uShot"].forEach((n, i) => gl.uniform1i(paint.at(n), i));
		const lid = pieces[6];
		const gone = ease(3.02, 3.4, f);
		const rise = narrow ? 0.24 : 0.12;
		// Each line waits, then the next one pushes it up and out
		const lift = narrow ? 0.2 : 0.42;
		const at = (k) => rise + (k ? lift : 0) + (ease(1.12, 1.62, f) + ease(2.3, 2.8, f) - k) * 2.1;
		gl.uniform1f(paint.at("uAspect"), aspect);
		gl.uniform1f(paint.at("uTime"), clock);
		gl.uniform1f(paint.at("uTypeOn"), slot === "end" || still ? 0 : ease(0, 0.6, intro) * (1 - gone));
		gl.uniform1f(paint.at("uLod"), lod);
		gl.uniform1f(paint.at("uCell"), cell);
		gl.uniform1f(paint.at("uCalm"), slot === "end" ? 1 : 1 - 0.25 * gone);
		gl.uniform4f(paint.at("uLine"), at(0), at(1), at(2), 0);
		gl.uniform1f(paint.at("uShotOn"), ease(2.75, 3.05, f));
		gl.uniform1f(paint.at("uFade"), ease(3.5, 3.95, f));
		gl.uniformMatrix3fv(paint.at("uLidR"), false, matrix(lid.q));
		gl.uniform4f(paint.at("uLidT"), ...lid.p, lid.s);
		gl.uniform2f(paint.at("uLidH"), HX * 0.965, HZ * 0.965);
		gl.drawArrays(gl.TRIANGLES, 0, 3);

		gl.bindFramebuffer(gl.FRAMEBUFFER, null);
		smooth.use();
		gl.bindTexture(gl.TEXTURE_2D, picture);
		gl.uniform1i(smooth.at("uImg"), 0);
		gl.uniform2f(smooth.at("uPx"), 1 / canvas.width, 1 / canvas.height);
		gl.drawArrays(gl.TRIANGLES, 0, 3);

		if (slot === "film" && !still) {
			for (const c of captions) {
				const [a, b] = c.dataset.at.split(" ").map(Number);
				c.classList.toggle("on", f >= a && f < b);
			}
			if (rail) rail.style.setProperty("--f", (f / 4).toFixed(4));
			document.documentElement.classList.toggle("in-film", f < 3.6);
		}
		return dt;
	};

	const tick = (now) => {
		if (lost || !read() || document.hidden) {
			running = false;
			return;
		}
		const gap = now - before;
		draw(now);
		// Drop the glass one size after a sustained run of late frames, never for one slow frame
		// (a very late frame counts for more, so a slow computer settles in well under a second)
		if (gap < 400) late = gap > 21 ? late + Math.min(4, gap / 21) : Math.max(0, late - 1.5);
		if (late > 22 && step < SCALES.length - 1) {
			step += 1;
			late = 0;
		}
		requestAnimationFrame(tick);
	};
	const wake = () => {
		if (lost) return;
		if (still) {
			read();
			draw(performance.now());
		} else if (!running) {
			running = true;
			before = performance.now();
			requestAnimationFrame(tick);
		}
	};

	addEventListener("pointermove", (e) => {
		pointer.x = (e.clientX / innerWidth) * 2 - 1;
		pointer.y = 1 - (e.clientY / innerHeight) * 2;
	}, { passive: true });
	addEventListener("scroll", wake, { passive: true });
	addEventListener("resize", wake);
	document.addEventListener("visibilitychange", wake);
	canvas.addEventListener("webglcontextlost", (e) => {
		// The page falls back to its plain hero; nothing more is drawn
		lost = true;
		document.documentElement.classList.remove("gl", "in-film");
	});

	Promise.all([document.fonts.load("650 200px Geist", "Many chains"), document.fonts.ready]).then(() => {
		document.documentElement.classList.add("gl");
		loadShot();
		wake();
		window.ezFilm = { size: () => ({ step, glass: size, f }) };
	});
})();
