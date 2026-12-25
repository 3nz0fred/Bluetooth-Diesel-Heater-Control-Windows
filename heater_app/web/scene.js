/* The glass heater: a cutaway drawn on the GPU from the live readings. Pass 1 ray-marches the heater, tank and soot
   into a texture; pass 2 bends that texture through every visible panel (.g). Nothing moves, so nothing is drawn, at standby.
   The Android app runs the same scene from Scene.kt. */
const Scene = (() => {
  'use strict';
  const FS_SCENE = `#version 300 es
precision highp float;out vec4 o;uniform vec2 R;uniform float T,uFan,uFlame,uGlow,uHeat,uFuel,uAir,uFov,uTank,uSlosh,uSoot,uBurn,uPeek,uDay,uPump;uniform vec3 uBg0,uBg1,uTint,uDye,uAbs;uniform vec3 ro;uniform mat3 cam;uniform vec2 off;
float h(vec3 p){p=fract(p*.3183+.1);p*=17.;return fract(p.x*p.y*p.z*(p.x+p.y+p.z));}
float n(vec3 x){vec3 i=floor(x),f=fract(x);f=f*f*(3.-2.*f);return mix(mix(mix(h(i),h(i+vec3(1,0,0)),f.x),mix(h(i+vec3(0,1,0)),h(i+vec3(1,1,0)),f.x),f.y),mix(mix(h(i+vec3(0,0,1)),h(i+vec3(1,0,1)),f.x),mix(h(i+vec3(0,1,1)),h(i+1.),f.x),f.y),f.z);}
float cyl(vec3 p,float a,float b,float r){vec2 d=vec2(length(p.yz)-r,abs(p.x-(a+b)*.5)-(b-a)*.5);return min(max(d.x,d.y),0.)+length(max(d,0.));}
float cap(vec3 p,vec3 a,vec3 b,float r){vec3 q=p-a,e=b-a;return length(q-e*clamp(dot(q,e)/dot(e,e),0.,1.))-r;}
float box(vec3 p,vec3 b){vec3 q=abs(p)-b;return length(max(q,0.))+min(max(q.x,max(q.y,q.z)),0.);}
vec2 u(vec2 a,float d,float m){return d<a.x?vec2(d,m):a;}
// Materials: 1 aluminium (8 turned, darker), 2 dark motor, 3 burner steel, 4 exchanger, 5 glow plug tip, 6 fuel line, 7 brass
vec2 map(vec3 p){vec2 r=vec2(9,0);
 // Fan: one motor with an impeller on each side, mirrored about the middle of the motor. s runs from backplate to inlet
 if(p.x<-1.&&p.y>-1.02){float l=length(p.yz),s=abs(p.x+1.8)-.24,y=clamp(s/.36,0.,1.),k=1.0471976,a=atan(p.z,p.y)-uFan,g=a+(l-.3)*1.7-y*y*.85,b=mod(g+k*.5,k)-k*.5,w=mix(.016,.007,smoothstep(.15,.6,l)),q=l-mix(.655,.47,y*y*(3.-2.*y));
  // Six full blades with six shorter ones between them, thinner towards the tips
  float full=max(abs(sin(b)*l)-w,max(s-.36,-s)),part=max(abs(sin(mod(g,k)-k*.5)*l)-w,max(s-.2-.05*l,-s));
  r=u(r,max(min(full,part),q)*.6-.002,1.);
  // Hub flaring into the back plate, then the shaft nut
  r=u(r,max(l-.115-.4*pow(1.-clamp(s/.36,0.,1.),3.2),max(s-.375,-s))*.62-.004,8.);
  float nut=max(max(abs(cos(mod(a,k)-k*.5)*l)-.062,s-.4),.3-s)-.006;r=u(r,nut,7.);r=u(r,max(l-.026,abs(s-.38)-.05)-.004,1.);
  r=u(r,max(l-.665+.012*smoothstep(-.01,.02,s),abs(s)-.014)-.007,8.);
  // Motor: ribbed body with an end ring on each side
  float mx=p.x+1.8;r=u(r,(cyl(p,-1.97,-1.63,.3+.007*cos(mx*75.)*step(abs(mx),.13))-.025)*.8,2.);r=u(r,max(abs(l-.325)-.012,abs(abs(mx)-.165)-.018)-.004,1.);}
 float cut=max(-p.z+.02,-p.y-.24);
 float tube=max(abs(length(p.yz)-.52)-.025,abs(p.x+.17)-.93);
 r=u(r,max(tube,-max(cut,-1.))+0.,3.);
 r=u(r,cyl(p,-1.16,-1.1,.52),3.);
 // Exchanger: fins run lengthways, along the airflow
 if(p.x>.55){float l=length(p.yz),k=.2856,g=mod(atan(p.z,p.y)+k*.5,k)-k*.5,c=max(abs(l-.44)-.05,abs(p.x-1.6)-.82),f=max(max(abs(sin(g)*l)-.016,max(l-.76,.42-l)),abs(p.x-1.62)-.76)-.008;r=u(r,min(c,f),4.);r=u(r,cyl(p,.76,.8,.52),3.);}
 r=u(r,cap(p,vec3(-.98,1.02,.1),vec3(-.93,.72,.08),.085),7.);r=u(r,cap(p,vec3(-.93,.72,.08),vec3(-.8,.2,.04),.042),5.);
 r=u(r,cap(p,vec3(2.2,-1.22,.3),vec3(-.98,-1.22,.3),.045),6.);r=u(r,cap(p,vec3(-.98,-1.22,.3),vec3(-.98,-.5,.1),.045),6.);r=u(r,cap(p,vec3(-.98,-.5,.1),vec3(-.98,-.1,.02),.035),6.);
 r=u(r,box(p-vec3(.55,-1.22,.3),vec3(.26,.1,.1))-.035,7.);return r;}
float nE=.0016;   // how far apart a slope is measured: about half a pixel, so thin bright edges do not break into dashes
vec3 nor(vec3 p){vec2 e=vec2(1,-1)*nE;return normalize(e.xyy*map(p+e.xyy).x+e.yyx*map(p+e.yyx).x+e.yxy*map(p+e.yxy).x+e.xxx*map(p+e.xxx).x);}
vec3 env(vec3 d){float a=smoothstep(.12,.0,abs(d.y-.62+d.x*.15))*smoothstep(.95,.5,abs(d.x));float b=smoothstep(.1,.0,abs(d.x+.78))*smoothstep(.8,.1,abs(d.y));
 return mix(uBg0*.8+vec3(.012),uBg1*1.2+vec3(.05),smoothstep(-.5,.8,d.y))*mix(1.,.16,uDay)+vec3(1.,.95,.9)*a*mix(2.4,1.5,uDay)+uTint*b*1.5;}
float gl(vec3 p){vec2 d=vec2(length(p.yz)-.72,abs(p.x-.02)-2.3);return min(max(d.x,d.y),0.)+length(max(d,0.))-.27;}
vec3 gn(vec3 p){vec2 e=vec2(.002,0);return normalize(vec3(gl(p+e.xyy)-gl(p-e.xyy),gl(p+e.yxy)-gl(p-e.yxy),gl(p+e.yyx)-gl(p-e.yyx)));}
const vec3 TC=vec3(3.25,-.8,1.55),TB=vec3(.72,.6,.42);
// Tank fittings: brass cap, pick-up tube, and the line to the pump
vec2 map2(vec3 p){vec3 q=p-TC;vec2 r=vec2(9,0);float c=max(length(q.xz-vec2(.36,0))-.17-.012*cos(atan(q.z,q.x-.36)*14.),abs(q.y-.68)-.07);r=u(r,c-.012,7.);r=u(r,max(length(q.xz-vec2(-.38,0))-.085,abs(q.y-.64)-.05)-.01,1.);
 r=u(r,cap(q,vec3(-.38,.72,0),vec3(-.38,-.5,0),.03),1.);r=u(r,cap(q,vec3(-.38,.72,0),vec3(-.92,.72,-.1),.038),6.);r=u(r,cap(q,vec3(-.92,.72,-.1),vec3(-.98,-.42,-1.25),.038),6.);r=u(r,cap(p,TC+vec3(-.98,-.42,-1.25),vec3(2.2,-1.22,.3),.038),6.);return r;}
vec3 nor2(vec3 p){vec2 e=vec2(1,-1)*nE;return normalize(e.xyy*map2(p+e.xyy).x+e.yyx*map2(p+e.yyx).x+e.yxy*map2(p+e.yxy).x+e.xxx*map2(p+e.xxx).x);}
float tk(vec3 p){return box(p-TC,TB-.13)-.13;}
vec3 tn3(vec3 p){vec2 e=vec2(.002,0);return normalize(vec3(tk(p+e.xyy)-tk(p-e.xyy),tk(p+e.yxy)-tk(p-e.yxy),tk(p+e.yyx)-tk(p-e.yyx)));}
float wave(vec2 p){return uSlosh*(.1*sin(p.x*2.6+T*5.2)+.035*sin(p.x*6.-T*7.+p.y*4.))+.006*sin(p.x*9.+T*2.2)*uAir+.005*sin(p.y*13.-T*2.7+p.x*5.)*uAir;}
vec3 heat(float t){return vec3(1.,.27,.05)*smoothstep(.15,1.,t)*.75+vec3(1.,.62,.2)*smoothstep(.7,1.4,t)*.55;}
float flick(){return .85+.15*n(vec3(T*7.,0,0));}
vec3 flame(vec3 a,vec3 d,float t0,float t1){vec3 c=vec3(0);float L=.25+1.45*uFlame,dt=(t1-t0)/26.;if(uFlame<.02||dt<=0.)return c;float t=t0+dt*h(vec3(gl_FragCoord.xy,fract(T)));
 for(int i=0;i<26;i++,t+=dt){vec3 p=a+d*t;float x=(p.x+1.02)/L;if(x<0.||x>1.15)continue;float l=length(p.yz);vec3 q=vec3(p.x*2.6-T*4.2,p.yz*5.+vec2(0,T*.6));float w=n(q)*.6+n(q*2.1)*.3+n(q*4.3)*.12;
  float rad=(.12+.32*sqrt(clamp(x*1.5,0.,1.)))*(1.05-x*.62);float s=smoothstep(rad,rad*.15,l+(w-.5)*.42*(.35+x));s*=smoothstep(1.15,.55,x+w*.35-.12);
  vec3 k=mix(vec3(.12,.35,1.),vec3(1.,.36,.06),smoothstep(.05,.3,x));k=mix(k,vec3(1.,.82,.42),s*s*smoothstep(.12,.35,x));c+=k*s*dt*4.4*(.45+uFlame);}
 return c;}
vec3 lit(vec3 p,vec3 dir,float hit,float fl){vec3 N=nor(p);vec3 L=normalize(vec3(-.45,.9,.6)),al=vec3(.62,.63,.65);float ro2=.35;
   if(hit==2.)al=vec3(.045);if(hit==1.)al=vec3(.8,.82,.85);if(hit==8.)al=vec3(.5,.52,.55);if(hit==3.)al=vec3(.36,.31,.29);if(hit==4.)al=vec3(.5,.44,.41);if(hit==5.)al=vec3(.4);if(hit==6.)al=vec3(.5,.22,.08);if(hit==7.)al=vec3(.78,.5,.24);
   // Carbon crust on the inside of the burner, with ember edges while it burns off
   float cr=0.,em=0.;if(hit==3.&&length(p.yz)<.527){float w=smoothstep(.24,.76,n(p*6.)*.5+n(p*15.)*.32+n(p*34.)*.18),e=uSoot*1.02-.03;cr=smoothstep(w-.1,w+.04,e)*smoothstep(0.,.06,uSoot);em=cr*(1.-smoothstep(.0,.13,abs(e-w-.02)))*uBurn;N=normalize(N+cr*1.5*(vec3(n(p*24.),n(p*24.+9.),n(p*24.+21.))-.5)+cr*.8*(vec3(n(p*60.),n(p*60.+5.),n(p*60.+31.))-.5));al=mix(al*(1.-.45*uPeek),vec3(.055,.045,.042)*(.5+n(p*19.)),cr);}
   float ao=clamp(map(p+N*.09).x/.09,.15,1.)*clamp(map(p+N*.25).x/.25+.25,.3,1.);
   vec3 c=al*(max(dot(N,L),0.)*.62+.09+.09*N.y+uDay*(hit==3.?.02:.22))*ao;if(hit==1.||hit==8.)c+=al*(.34*max(dot(N,normalize(vec3(-.75,.15,.65))),0.)+.16*pow(1.-max(dot(N,-dir),0.),3.))*ao;c+=al*env(reflect(dir,N))*(hit==6.||hit==3.?.4:hit==2.?.5:.85*(1.-.55*cr))*ao+(hit==3.?al*uPeek*mix(.1,1.5,cr)*(.25+.9*max(dot(N,normalize(vec3(.35,.5,.8))),0.)):vec3(0))+vec3(.5,.36,.27)*cr*uPeek*pow(max(dot(reflect(dir,N),normalize(vec3(.3,.6,.75))),0.),9.)*.55;
   vec3 lp=vec3(-.35+.4*uFlame,0.,.12)-p;float ld=dot(lp,lp);c+=al*vec3(1.,.42,.13)*fl*(max(dot(N,normalize(lp)),0.)*.8+.2)*1.5/(1.+ld*3.2);
   if(hit==3.){c+=heat(uHeat*.9)*.35*smoothstep(-1.1,.6,p.x)*(1.-cr);c+=vec3(2.6,.62,.1)*em*(.55+.45*n(p*13.+vec3(0,T*2.5,T)));}
   if(hit==4.)c+=heat(uHeat*(1.12-(p.x-.8)*.3))*(.35+.5*smoothstep(.76,.42,length(p.yz)));
   if(hit==5.)c+=vec3(1.6,.6,.2)*uGlow*smoothstep(.72,.2,p.y)*2.4;
   if(hit==6.){float s=p.y>-1.15?.98+(p.y+1.22):-p.x;float d=smoothstep(.62,.95,sin(s*9.-uFuel*6.2832));c+=vec3(1.,.55,.12)*(.12+d*mix(.1,1.25,uPump));}
   return c;}
// The light on the glass shell where a ray meets it
vec3 shine(vec3 p,vec3 rd,vec3 N,out float rf){float k=1.-max(dot(N,-rd),0.),f=pow(k,4.);rf=min(1.,f+.55*pow(k,1.6));return env(reflect(rd,N))*(.045+.7*f)*(1.-.5*uDay)+vec3(.8,.9,.95)*f*.06;}
void main(){vec2 v=(gl_FragCoord.xy-.5*R)/R.y*2.-off;vec3 rd=cam*normalize(vec3(v*uFov,-1.));nE=clamp(9.*uFov/R.y,.0016,.006);float fl=uFlame*flick();
 vec3 col=mix(uBg0,uBg1,exp(-dot(v,v)*.55));
 float far=1e3;
 if(rd.y<0.){float t=(-1.42-ro.y)/rd.y;vec3 p=ro+rd*t;float k=exp(-dot(p.xz,p.xz)*.07);vec3 rr=vec3(rd.x,-rd.y,rd.z);col=mix(col,uBg0*mix(1.5,.9,uDay)+vec3(.006)+env(rr)*.09,k);
  col+=vec3(1.,.38,.12)*fl*.55/(1.+dot(p-vec3(-.2,0,0),p-vec3(-.2,0,0))*1.1)*k;col+=heat(uHeat)*.28/(1.+dot(p.xz-vec2(1.6,0),p.xz-vec2(1.6,0))*1.6);
  float sh=smoothstep(1.3,.2,abs(p.z))*smoothstep(3.,2.2,abs(p.x));col*=1.-.45*sh;far=t;}
 // Air: cool in at the fan, warm out at the exchanger
 {float t=-ro.z/rd.z;vec3 p=ro+rd*t;if(t>0.&&t<far&&abs(p.x)>2.5&&abs(p.y)<1.1){float s=sign(p.x),e=abs(p.x)-2.5;float w=n(vec3(p.x*1.1-T*3.2*uAir,p.y*13.+n(vec3(p.x*1.5-T*2.,p.y*2.,3.))*2.,2.));w=pow(w,5.)*uAir*smoothstep(1.1*(1.+e*.1),.2,abs(p.y))*smoothstep(0.,.25,e)*exp(-e*.8);vec3 ac=s>0.?mix(vec3(.5),vec3(1.7,.62,.2),clamp(uHeat*1.4,0.,1.)):vec3(.35,.85,1.05);col=mix(col+w*ac*1.3,mix(col,ac*vec3(.75,.6,.6),clamp(w*2.6,0.,.85)),uDay);}}
 vec3 bc=vec3(0.,-.12,0.),bs=vec3(2.68,1.24,1.02),m=1./rd,a=m*(ro-bc),b=abs(m)*bs,t1=-a-b,t2=-a+b;float tn=max(max(t1.x,t1.y),t1.z),tf=min(min(t2.x,t2.y),t2.z);
 if(tn<tf&&tf>0.){tn=max(tn,0.);
  float px=2.*uFov/R.y,tg=tn,gm=1.,gt=0.;bool g=false;for(int i=0;i<36;i++){float d=gl(ro+rd*tg);if(d<.002){g=true;break;}if(d<gm*px*tg){gm=d/(px*tg);gt=tg;}tg+=d;if(tg>tf)break;}
  vec3 dir=rd,o2=ro;vec3 rim=vec3(0);float rf=0.;if(g){vec3 p=ro+rd*tg,N=gn(p);rim=shine(p,rd,N,rf);vec3 bent=normalize(mix(rd,refract(rd,N,.82),.3));dir=bent;o2=p-bent*tg;}
  else if(gt>0.){vec3 p=ro+rd*gt;rim=shine(p,rd,gn(p),rf)*(1.-gm);rf*=1.-gm;}
  // Edges: a ray that slips past a part within a pixel (pd at pt) takes on some of its colour, so outlines are smooth
  float t=tn,hit=0.,pd=9.,pt=0.,pm=0.,et=0.,eh=0.,ec=0.;for(int i=0;i<110;i++){vec2 d=map(o2+dir*t);if(d.x<px*t*.4){hit=d.y;break;}
   if(d.x>pd&&ec==0.&&pd<px*pt*1.4){ec=1.4-pd/(px*pt);et=pt;eh=pm;}pd=d.x;pt=t;pm=d.y;t+=d.x*.82;if(t>tf+.3)break;}
  if(hit>0.)col=lit(o2+dir*t,dir,hit,fl);
  if(ec>0.)col=mix(col,min(lit(o2+dir*et,dir,eh,fl),vec3(1.4)),min(ec,1.));
  float fa=max(tn,0.),fb=min(t,tf);
  // Clip the flame march to the burner cylinder
  vec2 od=o2.yz,dd=dir.yz;float A=dot(dd,dd),B=dot(od,dd),C=dot(od,od)-.24,D=B*B-A*C;if(D>0.){D=sqrt(D);fa=max(fa,(-B-D)/A);fb=min(fb,(-B+D)/A);col+=flame(o2,dir,fa,fb)*(1.-.72*uPeek);}
  col=col*(1.-.62*uDay*rf)+rim;}

 // Fuel tank: clear shell, liquid tinted by how much of it the ray crosses
 {vec3 m2=1./rd,a2=m2*(ro-vec3(3.05,-.62,1.18)),b2=abs(m2)*vec3(1.02,.84,.98),q1=-a2-b2,q2=-a2+b2;float n2=max(max(q1.x,q1.y),q1.z),f2=min(min(q2.x,q2.y),q2.z);
 if(n2<f2&&f2>0.){float t=max(n2,0.);bool h2=false;float mt=0.;for(int i=0;i<56;i++){vec2 d=map2(ro+rd*t);if(d.x<.0045*t*uFov){h2=true;mt=d.y;break;}t+=d.x*.85;if(t>f2)break;}
  float ts=h2?t:1e3;if(h2){vec3 p=ro+rd*t,N=nor2(p),L=normalize(vec3(-.45,.9,.6)),al=mt==7.?vec3(.78,.5,.24):mt==6.?vec3(.5,.22,.08):vec3(.6);col=al*(max(dot(N,L),0.)*.65+.12+uDay*.2)+al*env(reflect(rd,N))*.8;if(mt==6.)col+=vec3(1.,.55,.12)*(.1+mix(.08,1.1,uPump)*smoothstep(.62,.95,sin((p.y-p.z)*9.-uFuel*6.2832)));}
  float te=max(n2,0.);bool g2=false;for(int i=0;i<44;i++){float d=tk(ro+rd*te);if(d<.0015){g2=true;break;}te+=d;if(te>f2)break;}
  if(g2){vec3 p=ro+rd*te,N=tn3(p);float tx=te+.06;for(int i=0;i<26;i++){float d=-tk(ro+rd*tx);if(d<.002)break;tx+=max(d,.012);}
   float xe=min(tx,ts),lv=TC.y-TB.y+.05+uTank*(2.*TB.y-.14),hh=lv+wave(p.xz),l0=te,l1=te;bool top=false;
   if(p.y<hh){l1=xe;if(rd.y>0.){float tp=(hh-ro.y)/rd.y;l1=min(xe,tp);}}else if(rd.y<0.){float tp=(lv-ro.y)/rd.y;tp=(lv+wave((ro+rd*tp).xz)-ro.y)/rd.y;if(tp<xe){l0=tp;l1=xe;top=true;}}
   float len=max(l1-l0,0.);vec3 dye=mix(uDye,vec3(1.7,.13,.05),smoothstep(.2,.1,uTank));
   if(len>0.){vec3 c=ro+rd*mix(l0,l1,.5);float dp=clamp((lv-c.y)/1.1,0.,1.);col=col*exp(-len*uAbs)+dye*(1.-exp(-len*1.15))*(.3-.17*dp+.16*smoothstep(1.1,.0,length(c.xy-TC.xy-vec2(-.1,.1))));
    // Bubbles rise from the pick-up while the pump draws
    vec3 bp=ro+rd*mix(l0,l1,.35);vec2 g=vec2(bp.x*7.,bp.y*7.-T*1.1),id=floor(g);float rn=h(vec3(id,4.));vec2 o3=fract(g)-.5-.28*vec2(sin(rn*40.+T),cos(rn*70.));float bb=smoothstep(.035,.0,abs(length(o3)-.09*rn))*step(.72,rn)*uPump;col+=vec3(1.,.7,.35)*bb*.5;}
   if(top){vec2 s=(ro+rd*l0).xz,e=vec2(.02,0);vec3 wn=normalize(vec3(wave(s-e)-wave(s+e),.04,wave(s-e.yx)-wave(s+e.yx)));col+=env(reflect(rd,wn))*(.05+.8*pow(1.-max(dot(wn,-rd),0.),4.))+dye*.09;}
   col+=vec3(1.,.72,.36)*smoothstep(.014,.0,abs(p.y-hh))*.75;
   vec3 q=p-TC;if(q.z>TB.z-.05){float y2=(q.y+TB.y-.05)/(2.*TB.y-.14),k=fract(y2*4.+.5)-.5;float wd=.12;col+=vec3(.9)*smoothstep(.018,.008,abs(k)*.27)*step(TB.x-.1-wd,q.x)*step(q.x,TB.x-.1)*step(.05,y2)*step(y2,1.05)*.5;}
   float f=pow(1.-max(dot(N,-rd),0.),3.);col=col*(1.-uDay*min(.6,f*.6+.3*pow(1.-max(dot(N,-rd),0.),1.4)))+env(reflect(rd,N))*(.05+.75*f)*(1.-.5*uDay)+vec3(.85,.9,.95)*f*.09;}}}
 col=col*(2.51*col+.03)/(col*(2.43*col+.59)+.14);o=vec4(pow(clamp(col,0.,1.),vec3(1./2.2)),1.);}`;
  const FS_GLASS = `#version 300 es
precision highp float;out vec4 o;uniform sampler2D S;uniform vec2 R;uniform float dpr;uniform int N;uniform vec4 G[10];uniform float Q[10],K[10],uDay;uniform vec3 uPan;
float sd(vec2 p,vec2 b,float r){vec2 q=abs(p)-b+r;return min(max(q.x,q.y),0.)+length(max(q,0.))-r;}
vec3 tap(vec2 p,float l){return textureLod(S,clamp(p/R,.002,.998),l).rgb;}
vec3 soft(vec2 p,float l,float r){vec3 c=tap(p,l)*2.;c+=tap(p+vec2(r,r*.4),l)+tap(p+vec2(-r*.4,r),l)+tap(p-vec2(r,r*.4),l)+tap(p-vec2(-r*.4,r),l);return c/6.;}
// Smooths the steps left on slanted edges: blends along an edge, never across it
vec3 calm(vec2 p){vec2 e=R/vec2(textureSize(S,0));vec3 L=vec3(.3,.59,.11);float m=dot(tap(p,0.),L),a=dot(tap(p+e*vec2(-1,1),0.),L),b=dot(tap(p+e,0.),L),c=dot(tap(p-e,0.),L),d=dot(tap(p+e*vec2(1,-1),0.),L);
 float lo=min(m,min(min(a,b),min(c,d))),hi=max(m,max(max(a,b),max(c,d)));if(hi-lo<max(.02,hi*.08))return tap(p,0.);
 vec2 g=vec2(c+d-a-b,a+c-b-d);g=clamp(g/(min(abs(g.x),abs(g.y))+max((a+b+c+d)*.03,.008)),-6.,6.)*e;
 vec3 n=.5*(tap(p-g/6.,0.)+tap(p+g/6.,0.)),w=n*.5+.25*(tap(p-g*.5,0.)+tap(p+g*.5,0.));float y=dot(w,L);return y<lo||y>hi?n:w;}
void main(){vec2 p=gl_FragCoord.xy;vec3 c=calm(p);
 vec3 b=tap(p,3.)+tap(p,4.5)+tap(p,6.);b/=3.;c+=max(b-.38,0.)*.5*(1.-uDay);c*=1.-.3*(1.-.7*uDay)*dot(p/R-.5,p/R-.5);
 for(int i=0;i<N;i++){vec2 hs=G[i].zw*.5,q=p-G[i].xy-hs;float d=sd(q,hs,Q[i]);
  if(d>0.){c*=1.-K[i]*mix(.34,.12,uDay)*exp(-max(sd(q+vec2(0,10.*dpr),hs,Q[i]),0.)/(16.*dpr));continue;}
  vec2 e=vec2(1,0);vec2 g=normalize(vec2(sd(q+e.xy,hs,Q[i])-sd(q-e.xy,hs,Q[i]),sd(q+e.yx,hs,Q[i])-sd(q-e.yx,hs,Q[i]))+1e-5);
  float bz=min(24.*dpr,min(hs.x,hs.y)*.8),k=clamp(1.+d/bz,0.,1.),z=k*k*k;vec2 s=-g*z*58.*dpr;float l=mix(4.2,1.,k);
  vec3 f=vec3(soft(p+s*.9,l,7.*dpr).r,soft(p+s,l,7.*dpr).g,soft(p+s*1.12,l,7.*dpr).b);
  // Text sits on this: never brighter than Looks.GLASS.dark, never darker than Looks.GLASS.light
  vec3 dk=.32*(1.-exp(-(f*.5+uPan*.3)/.32)),lt=1.-.275*(1.-exp(-(1.-f*.7-uPan*.3)*.6/.275));
  f=mix(mix(dk,lt,uDay),f*mix(1.15,1.02,uDay),z*.75);
  float li=dot(g,normalize(vec2(-.5,.85)));f+=vec3(1.,.96,.92)*(smoothstep(-2.4*dpr,-.4*dpr,d)*(.16+.6*max(li,0.)+.3*max(-li,0.)))+z*.09*max(li,0.)-uDay*vec3(.16,.15,.14)*smoothstep(-1.6*dpr,-.2*dpr,d)*max(-li,0.);
  c=mix(c,f,smoothstep(0.,-1.2,d)*K[i]);}
 c+=(fract(sin(dot(p,vec2(12.98,78.23)))*43758.5)-.5)/255.;o=vec4(c,1.);}`;
  const VS = '#version 300 es\nvoid main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(p*2.-1.,0,1);}';
  // Camera stops, one per section: target, half-width, half-height, turn, tilt. Narrow windows get tighter framing.
  const WIDE = [[[0.62, -0.12, 0], 4.25, 1.75, 0, 0], [[3.05, -0.72, 1.5], 2.1, 0.98, 0.5, 0.04], [[-0.2, -0.02, 0], 1.9, 0.72, 0.42, 0.24], [[0.62, -0.12, 0], 6, 2.6, 0.5, 0.12]];
  const NARROW = [[[0, 0, 0], 2.75, 1.75, -0.42, 0], [[3.2, -0.72, 1.5], 1.2, 0.98, 0.5, 0.04], [[-0.2, -0.02, 0], 1.18, 0.8, 0.42, 0.26], [[0, 0, 0], 4, 2.6, 0.2, 0.12]];
  // Where each label points on the heater
  const PARTS = { fan: [-2.04, 0.68, 0], plug: [-0.98, 1.02, 0.1], burner: [-0.1, 0.5, 0], exchanger: [1.7, 0.76, 0], pump: [0.55, -1.28, 0.4], tank: [3.25, 0.16, 1.55], soot: [-0.62, -0.54, 0] };
  // Where a label shows as the page scrolls (0 the heater, 1 the tank, 2 inside the burner): the first section, unless listed
  const SEEN = { tank: [0, 1], soot: [0, 2] };
  // Twelve blades. One that moves near half the gap in a frame looks as if it turns backwards, so a frame never turns the
  // fan further than 0.3 of a gap: at full speed that is a 30th of a second, and a late frame waits instead of jumping.
  const BLADE_GAP = Math.PI / 6;
  const fanTurn = (dt, speed) => Math.min(dt * speed * 4.7, BLADE_GAP * 0.3);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const cur = { fan: 0, flame: 0, glow: 0, heat: 0, pump: 0, tank: 1, soot: 0, burn: 0 };
  const want = Object.assign({}, cur);
  let look = { day: 0, bg0: [0.01, 0.01, 0.01], bg1: [0.05, 0.03, 0.02], tint: [0.45, 0.78, 0.86], pan: [0.1, 0.07, 0.06], glass: true };
  let dye = { dye: [1.9, 0.62, 0.09], abs: [0.55, 1.7, 4.8] };
  let gl, cv, stage, secs = [], layoutOf = () => ({}), on = false, dirty = true, slosh = 0, yaw = -0.32, pitch = 0.2, scale = 0.8, frameNow = null, first = true;
  const stats = { fps: 0, scale: 0.8, error: null, frames: 0 };

  function program(fs) {
    const mk = (t, src) => {
      const o = gl.createShader(t);
      gl.shaderSource(o, src); gl.compileShader(o);
      if (!gl.getShaderParameter(o, gl.COMPILE_STATUS) && !gl.isContextLost()) throw Error(gl.getShaderInfoLog(o));
      return o;
    };
    const p = gl.createProgram();
    gl.attachShader(p, mk(gl.VERTEX_SHADER, VS)); gl.attachShader(p, mk(gl.FRAGMENT_SHADER, fs)); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw Error(gl.getProgramInfoLog(p));
    const at = {};
    return { p, u: (n) => (n in at ? at[n] : (at[n] = gl.getUniformLocation(p, n))) };
  }

  /* canvas, scroll container, sections, layout() -> { left, top, bottoms[], tags[] }. False when WebGL 2 is missing. */
  function init(canvas, scroller, sections, layout, onLost) {
    cv = canvas; stage = scroller; secs = sections; layoutOf = layout;
    try {
      gl = cv.getContext('webgl2', { antialias: false, alpha: false, powerPreference: 'low-power' });
      if (!gl) throw Error('WebGL 2 is not available');
      build();
    } catch (e) {
      stats.error = String(e.message || e); gl = null;
      return false;
    }
    cv.addEventListener('webglcontextlost', (e) => { e.preventDefault(); frameNow = null; onLost(false); });
    cv.addEventListener('webglcontextrestored', () => { try { build(); onLost(true); poke(); } catch (e) { stats.error = String(e); } });
    addEventListener('resize', poke);
    document.addEventListener('visibilitychange', poke);
    reduced.addEventListener('change', poke);
    let lastTop = 0;
    stage.addEventListener('scroll', () => {
      if (!on) return;
      if (!reduced.matches) slosh = Math.min(1, slosh + Math.abs(stage.scrollTop - lastTop) / innerHeight * 0.5);
      lastTop = stage.scrollTop; poke();
    }, { passive: true });
    let from = null;
    stage.addEventListener('pointerdown', (e) => {
      if (!on || e.button || e.target.closest('.g,button,input,select')) return;
      from = [e.clientX, e.clientY, yaw, pitch];
      stage.setPointerCapture(e.pointerId);
    });
    stage.addEventListener('pointermove', (e) => {
      if (!from) return;
      if (!reduced.matches) slosh = Math.min(1, slosh + Math.abs(e.movementX) * 0.004);
      yaw = Math.max(-1.3, Math.min(1.1, from[2] - (e.clientX - from[0]) * 0.006));
      pitch = Math.max(-0.05, Math.min(0.9, from[3] + (e.clientY - from[1]) * 0.005));
      poke();
    });
    const drop = () => { from = null; };
    stage.addEventListener('pointerup', drop); stage.addEventListener('pointercancel', drop);
    return true;
  }

  function build() {
    const A = program(FS_SCENE), B = program(FS_GLASS), tex = gl.createTexture(), fb = gl.createFramebuffer();
    gl.bindVertexArray(gl.createVertexArray());
    const timer = gl.getExtension('EXT_disjoint_timer_query_webgl2');
    let query = null, cost = 0, tw = 0, th = 0, rest = 0, last = performance.now(), T = 0, fan = 0, fuel = 0, steady = 0, late = 0, n = 0, mark = last, queued = false, full = false;
    frameNow = () => { if (!queued) { queued = true; requestAnimationFrame(frame); } };

    function frame(now) {
      queued = false;
      if (!on || document.hidden || gl.isContextLost()) { last = now; return; }
      const still = reduced.matches;
      const easing = Object.keys(cur).some((k) => Math.abs(cur[k] - want[k]) > 0.004);
      const moving = !still && (cur.fan > 0.02 || cur.flame > 0.01 || cur.pump > 0.02 || slosh > 0.01);
      if (!dirty && !moving && !easing) { last = now; clearTimeout(rest); rest = setTimeout(() => { if (on && !gl.isContextLost()) draw(true); }, 120); return; }
      clearTimeout(rest);
      // The machinery runs at half rate unless the graphics card has plenty to spare; dragging, scrolling and changes at full
      if (!dirty && !easing && now - last < (full ? 14 : 30)) { frameNow(); return; }
      const wasDirty = dirty, dt = Math.min(0.1, (now - last) / 1000);
      last = now; dirty = false; stats.frames++;
      const ease = still || first ? 1 : 1 - Math.exp(-dt * 2.2);
      first = false;
      for (const k in cur) cur[k] += (want[k] - cur[k]) * (Math.abs(want[k] - cur[k]) < 0.004 ? 1 : ease);
      if (!still) {
        T += dt; fan += fanTurn(dt, cur.fan); fuel += dt * cur.pump * 2.2;
        slosh *= Math.exp(-dt * 0.9); if (slosh < 0.01) slosh = 0;
      }
      // Sharpness follows the graphics card: only steady half-rate frames count, since those should arrive every 33 ms
      n++;
      if (!wasDirty && !easing && dt < 0.09) { steady++; if (dt > 0.047) late++; }
      if (now - mark > 1000) {
        stats.fps = Math.round(n * 1000 / (now - mark)); n = 0; mark = now;
        // Aim for under a third of the graphics card's time; without a timer, go by late frames
        full = !!timer && cost > 0 && scale >= 1 && cost < (full ? 7 : 5.5);
        const heavy = timer ? cost > 11 : steady > 9 && late > steady * 0.25, light = timer ? cost > 0 && cost < (scale < 1 ? 7 : 2.5) : steady > 9 && late < steady * 0.06;
        if (heavy && scale > 0.35) scale = Math.max(0.35, scale * 0.85);
        else if (light) scale = Math.min(timer ? 1.5 : 1, scale * 1.08);    // beyond 1 only with a lot to spare: finer lines
        steady = late = 0; stats.cost = cost;
        stats.scale = scale;
      }
      if (timer && query && gl.getQueryParameter(query, gl.QUERY_RESULT_AVAILABLE)) {
        if (!gl.getParameter(timer.GPU_DISJOINT_EXT)) cost = cost * 0.8 + gl.getQueryParameter(query, gl.QUERY_RESULT) / 1e6 * 0.2;
        gl.deleteQuery(query); query = null;
      }
      const timing = timer && !query;
      if (timing) { query = gl.createQuery(); gl.beginQuery(timer.TIME_ELAPSED_EXT, query); }
      draw();
      if (timing) gl.endQuery(timer.TIME_ELAPSED_EXT);
      frameNow();
    }

    // fine: the last frame before standing still, drawn sharper than a moving one needs to be
    function draw(fine) {
      const L = layoutOf(), dpr = Math.min(devicePixelRatio || 1, 2), cw = innerWidth, ch = innerHeight;
      const W = Math.round(cw * dpr), H = Math.round(ch * dpr);
      if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
      const k = fine ? Math.min(1.5, 2400 / W) : scale * Math.min(1, 1500 / W), nw = Math.max(64, Math.round(W * k)), nh = Math.max(64, Math.round(H * k));
      gl.bindTexture(gl.TEXTURE_2D, tex);
      if (nw !== tw || nh !== th) {
        tw = nw; th = nh;
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, tw, th, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
        for (const [a, b] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
          [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, a, b);
        gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
      }
      // Frame the heater in the free space beside the rail and above the section's panels
      const vw = cw - L.left, asp = vw / ch, at = Math.max(0, Math.min(3, stage.scrollTop / Math.max(1, stage.clientHeight)));
      const i0 = Math.min(2, Math.floor(at)), e0 = at - i0, mx = e0 * e0 * (3 - 2 * e0), lerp = (a, b) => a + (b - a) * mx;
      const stops = vw < 700 ? NARROW : WIDE, P = stops[i0], Q = stops[i0 + 1], hd = L.top;
      const bot = lerp(L.bottoms[i0], L.bottoms[i0 + 1]), mid = hd + (bot - hd) / 2, room = Math.max(90, bot - hd - 10);
      const tgt = P[0].map((v, i) => lerp(v, Q[0][i])), yw = yaw + lerp(P[3], Q[3]), pt = pitch + lerp(P[4], Q[4]), dist = 9;
      const fov = lerp(Math.max(P[1] / asp, P[2] * ch / room), Math.max(Q[1] / asp, Q[2] * ch / room)) / dist;
      const oy = 1 - mid / ch * 2, ox = L.left / ch;
      const cy = Math.cos(yw), sy = Math.sin(yw), cp = Math.cos(pt), sp = Math.sin(pt);
      const z = [sy * cp, sp, cy * cp], x = [cy, 0, -sy], y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]];
      const ro = z.map((v, i) => v * dist + tgt[i]);
      gl.bindFramebuffer(gl.FRAMEBUFFER, fb); gl.viewport(0, 0, tw, th); gl.useProgram(A.p);
      gl.uniform2f(A.u('R'), tw, th); gl.uniform2f(A.u('off'), ox, oy); gl.uniform3fv(A.u('ro'), ro);
      gl.uniformMatrix3fv(A.u('cam'), false, [...x, ...y, ...z]);
      const f1 = { T: T % 600, uFan: fan % (Math.PI * 2), uFlame: cur.flame, uGlow: cur.glow, uHeat: cur.heat, uFuel: fuel % 1, uAir: cur.fan,
        uFov: fov, uTank: cur.tank, uSlosh: slosh, uSoot: cur.soot, uBurn: cur.burn, uPump: Math.min(1, cur.pump * 4), uPeek: Math.max(0, 1 - Math.abs(at - 2)), uDay: look.day };
      for (const key in f1) gl.uniform1f(A.u(key), f1[key]);
      const f3 = { uBg0: look.bg0, uBg1: look.bg1, uTint: look.tint, uDye: dye.dye, uAbs: dye.abs };
      for (const key in f3) gl.uniform3fv(A.u(key), f3[key]);
      gl.drawArrays(gl.TRIANGLES, 0, 3); gl.generateMipmap(gl.TEXTURE_2D);

      gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, W, H); gl.useProgram(B.p);
      gl.uniform1i(B.u('S'), 0); gl.uniform2f(B.u('R'), W, H); gl.uniform1f(B.u('dpr'), dpr);
      gl.uniform1f(B.u('uDay'), look.day); gl.uniform3fv(B.u('uPan'), look.pan);
      // Sections fade as they leave, so panels never pile up at the edges
      const shown = secs.map((e, i) => Math.max(0, 1 - Math.abs(at - i) * 2.4));
      secs.forEach((e, i) => { e.style.opacity = shown[i]; e.style.visibility = shown[i] < 0.02 ? 'hidden' : ''; });
      const g = [], q = [], ks = [];
      if (look.glass) for (const e of document.querySelectorAll('.g')) {
        const i = secs.indexOf(e.closest('.sec')), al = i < 0 ? 1 : shown[i], r = e.getBoundingClientRect();
        if (al < 0.02 || !r.width || r.bottom < 0 || r.top > ch || ks.length === 10) continue;
        ks.push(al); g.push(r.left * dpr, H - r.bottom * dpr, r.width * dpr, r.height * dpr);
        q.push(Math.min(parseFloat(getComputedStyle(e).borderTopLeftRadius) || 0, r.height / 2, r.width / 2) * dpr);
      }
      gl.uniform1i(B.u('N'), ks.length);
      if (ks.length) { gl.uniform1fv(B.u('K'), ks); gl.uniform4fv(B.u('G'), g); gl.uniform1fv(B.u('Q'), q); }
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      for (const tag of L.tags) {
        const p = PARTS[tag.dataset.part], d = p.map((v, i) => v - ro[i]), e = [x, y, z].map((a) => a[0] * d[0] + a[1] * d[1] + a[2] * d[2]);
        const X = L.left + (e[0] / -e[2] / fov / asp + 1) / 2 * vw, Y = (1 - (e[1] / -e[2] / fov + oy)) / 2 * ch;
        const up = ['pump', 'soot'].includes(tag.dataset.part) ? -8 : ['fan', 'burner'].includes(tag.dataset.part) ? 56 : 44;
        tag.style.opacity = Math.max(0, ...(SEEN[tag.dataset.part] || [0]).map((i) => 1 - Math.abs(at - i) * 3));
        tag.style.transform = `translate(${Math.max(L.left + 8, Math.min(cw - (tag.offsetWidth || 96) - 8, X))}px,${Math.max(hd - 34, Y - up)}px)`;
      }
    }
    // Frame cost on this machine: draw and wait for the GPU
    api.cost = () => {
      const px = new Uint8Array(4), a = [];
      for (let i = 0; i < 9; i++) { const t = performance.now(); draw(); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); a.push(performance.now() - t); }
      return { ms: +a.sort((m, o) => m - o)[4].toFixed(1), scale, size: [tw, th] };
    };
  }
  function poke() { dirty = true; if (on && frameNow) frameNow(); }
  const api = {
    init, stats, poke,
    show(v) { if (on === v) return; on = v; if (!v) secs.forEach((e) => { e.style.opacity = e.style.visibility = ''; }); poke(); },
    state(s) { let c = false; for (const k in s) if (Math.abs(want[k] - s[k]) > 1e-4) { want[k] = s[k]; c = true; } if (c && frameNow && on) frameNow(); },
    theme(l) { look = l; poke(); },
    fuel(d) { if (d !== dye) { dye = d; poke(); } },
    splash() { if (!reduced.matches) slosh = 1; poke(); },
  };
  return api;
})();
