'use strict';

const appearanceDefaults={theme:'dark',accent:'default',scale:100};
const appearanceColors={
  blue:{dark:'#60aaff',light:'#176dc0'},
  green:{dark:'#44d6a3',light:'#137855'},
  violet:{dark:'#b798f5',light:'#703db6'},
};
const appearanceSystemTheme=matchMedia('(prefers-color-scheme: light)');
const appearancePresets=[50,60,70,80,90,100,110,125,150];

function readAppearance(){
  try{
    const data=JSON.parse(localStorage.getItem('spotgrid-appearance')||'null');
    return {
      theme:['dark','light','system'].includes(data?.theme)?data.theme:localStorage.getItem('spotgrid-theme')==='light'?'light':'dark',
      accent:Object.hasOwn(appearanceColors,data?.accent)?data.accent:'default',
      scale:Number.isInteger(data?.scale)&&data.scale>=50&&data.scale<=150?data.scale:100,
    };
  }catch{return {...appearanceDefaults};}
}

let appearance=readAppearance();
let appearanceFrame=0;

function applyAppearance(){
  const light=appearance.theme==='light'||appearance.theme==='system'&&appearanceSystemTheme.matches;
  const body=document.body;
  body.classList.toggle('light',light);
  body.style.zoom=appearance.scale===100?'':appearance.scale+'%';
  const accent=appearanceColors[appearance.accent]?.[light?'light':'dark'];
  if(accent){
    body.style.setProperty('--accent',accent);
    body.style.setProperty('--accent-bg',accent+'22');
  }else{
    body.style.removeProperty('--accent');
    body.style.removeProperty('--accent-bg');
  }
  cancelAnimationFrame(appearanceFrame);
  appearanceFrame=requestAnimationFrame(()=>{
    if(chartView())drawPrice();
    if(state.tab==='volatility'&&state.vol)drawVol();
    for(const plot of document.querySelectorAll('.js-plotly-plot')){
      if(plot.clientWidth&&plot.clientHeight)Plotly.Plots.resize(plot);
    }
  });
}

function bindAppearance(){
  const dialog=$('appearanceDialog');
  const theme=$('appearanceTheme'),accent=$('appearanceAccent'),scale=$('appearanceScale');
  const presets=$('appearancePresets');
  for(const value of appearancePresets){
    const button=document.createElement('button');
    button.type='button';button.className='small-button';button.dataset.scale=String(value);button.textContent=value+'%';
    button.onclick=()=>change({scale:value});
    presets.append(button);
  }
  const sync=()=>{
    theme.value=appearance.theme;
    accent.value=appearance.accent;
    scale.value=String(appearance.scale);
    $('appearanceScaleValue').textContent=appearance.scale+'%';
    scale.setAttribute('aria-valuetext',appearance.scale+'%');
    for(const button of presets.children)button.setAttribute('aria-pressed',String(Number(button.dataset.scale)===appearance.scale));
  };
  const change=values=>{
    appearance={...appearance,...values};
    try{localStorage.setItem('spotgrid-appearance',JSON.stringify(appearance));}catch{/* Keep the current view. */}
    sync();applyAppearance();
  };
  $('appearanceButton').onclick=()=>dialog.showModal();
  $('appearanceReset').onclick=()=>change(appearanceDefaults);
  theme.onchange=()=>change({theme:theme.value});
  accent.onchange=()=>change({accent:accent.value});
  scale.oninput=()=>change({scale:Number(scale.value)});
  appearanceSystemTheme.addEventListener('change',()=>{if(appearance.theme==='system')applyAppearance();});
  sync();
}

applyAppearance();
document.addEventListener('DOMContentLoaded',bindAppearance);
