// Fait tourner la planète. Sans WebGL 2, ou si l'appareil demande moins d'animations, l'image fixe reste seule.
(()=>{
const TURN=90,FPS=30,calm=matchMedia("(prefers-reduced-motion: reduce)");
const cv=document.createElement("canvas"),gl=cv.getContext("webgl2",{antialias:false,powerPreference:"low-power"});
if(!gl)return;
cv.className="globe";cv.setAttribute("aria-hidden","true");
const VS=`#version 300 es
in vec2 p;out vec2 v;void main(){v=vec2(p.x,-p.y)*1.25;gl_Position=vec4(p,0,1);}`;
// Même géométrie et même éclairage que planet.webp : seule la surface tourne.
const FS=`#version 300 es
precision highp float;in vec2 v;out vec4 o;uniform sampler2D map;uniform float turn;
void main(){
 float r=length(v),px=fwidth(v.x),cov=clamp((1.-r)/px+.5,0.,1.);
 vec2 s=v*min(1.,.9995/max(r,1e-5));float z=sqrt(1.-dot(s,s));
 float X=s.x*cos(.42)+s.y*sin(.42),Y=-s.x*sin(.42)+s.y*cos(.42);
 float Y2=Y*cos(.35)-z*sin(.35),Z2=Y*sin(.35)+z*cos(.35);
 float u=atan(X,Z2)/6.2831853+.5,w=fract(u+.5),t=asin(clamp(Y2,-1.,1.))/3.1415927+.5;
 vec2 gx=vec2(abs(dFdx(u))<abs(dFdx(w))?dFdx(u):dFdx(w),dFdx(t)),gy=vec2(abs(dFdy(u))<abs(dFdy(w))?dFdy(u):dFdy(w),dFdy(t));
 vec3 a=pow(textureGrad(map,vec2(u-turn,t),gx,gy).rgb,vec3(2.2))*1.2;
 vec3 n=vec3(s,z);
 float d=dot(n,normalize(vec3(-.66,-.62,-.62))),g=dot(n,normalize(vec3(.70,.62,-.40)));
 float day=smoothstep(-.06,.55,d),gd=smoothstep(.05,.95,g),rim=pow(1.-z,3.);
 vec3 cool=vec3(.10,.34,.52);
 vec3 c=a*vec3(1.25,1.05,.82)*day*1.25+a*cool*gd*.42+cool*rim*gd*1.1+vec3(1.,.72,.42)*rim*day*.55+a*.006;
 c=pow(clamp(c,0.,1.),vec3(1./2.2))+(fract(sin(dot(gl_FragCoord.xy,vec2(12.9898,78.233)))*43758.5453)-.5)/255.;
 o=vec4(c*cov,cov);
}`;
let loc,ready=false,pic,angle=0,last=0,queued=0;
function setup(){
  const pr=gl.createProgram();
  for(const[k,src]of[[gl.VERTEX_SHADER,VS],[gl.FRAGMENT_SHADER,FS]]){const s=gl.createShader(k);gl.shaderSource(s,src);gl.compileShader(s);gl.attachShader(pr,s)}
  gl.bindAttribLocation(pr,0,"p");gl.linkProgram(pr);if(!gl.getProgramParameter(pr,gl.LINK_STATUS))return false;
  gl.useProgram(pr);loc=gl.getUniformLocation(pr,"turn");
  gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,3,-1,-1,3]),gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);gl.vertexAttribPointer(0,2,gl.FLOAT,false,0,0);
  gl.bindTexture(gl.TEXTURE_2D,gl.createTexture());gl.texImage2D(gl.TEXTURE_2D,0,gl.RGB,gl.RGB,gl.UNSIGNED_BYTE,pic);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
  gl.generateMipmap(gl.TEXTURE_2D);return true}
function paint(){
  const n=Math.min(1200,Math.round(cv.clientWidth*Math.min(devicePixelRatio||1,2)));if(!n)return;
  if(cv.width!==n)cv.width=cv.height=n;
  gl.viewport(0,0,n,n);gl.uniform1f(loc,angle);gl.drawArrays(gl.TRIANGLES,0,3)}
function frame(t){
  queued=0;if(!ready||calm.matches||!cv.isConnected||document.hidden)return;
  queued=requestAnimationFrame(frame);
  const dt=t-last;if(dt<1000/FPS-4)return;last=t;
  const b=cv.getBoundingClientRect();if(b.bottom<0||b.top>innerHeight)return;
  angle=(angle+Math.min(dt,100)/1000/TURN)%1;paint()}
// La page réécrit l'horloge à chaque mise à jour : on y replace la même planète avant l'affichage.
function mount(){
  if(!ready||calm.matches)return cv.remove();
  const img=document.querySelector(".dial img");
  if(img&&img.nextSibling!==cv){img.after(cv);paint()}
  if(img&&!queued)queued=requestAnimationFrame(frame)}
cv.addEventListener("webglcontextlost",e=>{e.preventDefault();ready=false;mount()});
cv.addEventListener("webglcontextrestored",()=>{ready=setup();mount()});
new MutationObserver(mount).observe(document.getElementById("main"),{childList:true,subtree:true});
document.addEventListener("visibilitychange",mount);calm.addEventListener("change",mount);
pic=new Image();pic.onload=()=>{ready=setup();mount()};pic.src="assets/surface.webp";
})();
