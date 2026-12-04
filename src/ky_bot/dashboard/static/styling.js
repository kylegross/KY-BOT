"use strict";

// This editor changes existing form values; preview and publication remain server-owned.
function initializeStyling(scope = document) {
  for (const editor of scope.querySelectorAll('[data-styling-editor]')) {
    if (editor.dataset.ready) continue;
    editor.dataset.ready = 'true';
    const field = editor.querySelector('[data-styling-state]');
    let state = JSON.parse(field.value), active = 'base';
    state.colors ||= {}; state.saved ||= {}; state.overrides ||= {};
    const target = editor.querySelector('[data-styling-target]');
    const mode = editor.querySelector('[data-styling-mode]');
    const picker = editor.querySelector('[data-hex]');
    const presets = {silver_neon:['Silver Neon','#D6E2F3'],dark_silver:['Dark Silver','#BDC3CA'],gold:['Gold','#E8C47C'],red_iridescent:['Iridescent Red','#BC344F']};
    const current = () => target.value === 'overall' ? state.overall : (state.overrides[target.value] || {mode:'inherit',palette:null});
    function palette(key = target.value) {
      const item = key === 'overall' ? state.overall : state.overrides[key];
      if (!item || item.mode === 'inherit') return palette('overall');
      if (presets[item.mode]) return {base:presets[item.mode][1]};
      if (item.mode.startsWith('saved:')) return state.saved[item.mode.slice(6)];
      if (item.mode.startsWith('color:')) return {base:state.colors[item.mode.slice(6)]};
      return item.palette || {base:'#BDC3CA'};
    }
    const color = key => palette()[key] || ({highlight:'#F6F8FC',shadow:'#252B34',accent:palette().base}[key]);
    function change() {
      field.value = JSON.stringify(state);
      field.dispatchEvent(new Event('input',{bubbles:true}));
      editor.dispatchEvent(new CustomEvent('styling:changed',{bubbles:true,detail:{state,palette}}));
    }
    function render() {
      const value = current().mode;
      mode.replaceChildren();
      if (target.value !== 'overall') mode.add(new Option('Follow overall palette','inherit'));
      for (const [key,[label]] of Object.entries(presets)) mode.add(new Option(label,key));
      for (const name of Object.keys(state.saved)) mode.add(new Option('Palette · '+name,'saved:'+name));
      for (const name of Object.keys(state.colors)) mode.add(new Option('Color · '+name,'color:'+name));
      if(!editor.dataset.solidOnly)mode.add(new Option('Custom metallic palette…','custom'));
      mode.add(new Option('Solid custom color…','solid'));
      mode.value = value;
      const custom = ['custom','solid'].includes(value), solid = value === 'solid'||editor.dataset.solidOnly;
      editor.querySelector('[data-styling-workspace]').hidden = !custom;
      editor.querySelector('[data-styling-inheritance]').textContent = target.value === 'overall'
        ? 'All elements follow this palette unless you add an override.'
        : value === 'inherit' ? 'This element follows the overall palette.' : 'Only this element uses these colors.';
      for (const button of editor.querySelectorAll('[data-styling-swatch]')) {
        const key = button.dataset.stylingSwatch;
        button.hidden = solid && key !== 'base';
        button.setAttribute('aria-pressed',String(key===active));
        button.querySelector('i').style.background = color(key);
        button.querySelector('small').textContent = palette()[key] || 'Automatic';
      }
      picker.value = palette()[active] || '';
      picker.closest('[data-color-field]').dispatchEvent(new CustomEvent('color-preview',{detail:color(active)}));
      editor.querySelector('[data-styling-auto]').hidden = active === 'base';
      const bar = editor.querySelector('.styling-palette-bar');
      bar.style.background = `linear-gradient(90deg,${color('shadow')},${color('base')},${color('highlight')},${color('accent')})`;
      const count = Object.values(state.overrides).filter(item=>item.mode!=='inherit').length;
      editor.querySelector('[data-styling-status]').textContent = count ? `${count} element ${count===1?'override':'overrides'}. Everything else follows the overall palette.` : 'All elements follow the overall palette.';
    }
    target.addEventListener('change',()=>{active='base';render();});
    mode.addEventListener('change',()=>{
      const item = {mode:mode.value,palette:['custom','solid'].includes(mode.value)?structuredClone(palette()):null};
      if (target.value==='overall') state.overall=item;else state.overrides[target.value]=item;
      active='base';render();change();
    });
    editor.querySelector('[data-styling-swatches]').addEventListener('click',event=>{
      const button=event.target.closest('[data-styling-swatch]');if(!button)return;active=button.dataset.stylingSwatch;render();
    });
    const update = () => {
      if (!['custom','solid'].includes(current().mode)) return;
      if (picker.value && !/^#?[\da-f]{6}$/i.test(picker.value)) return;
      current().palette[active] = picker.value ? '#'+picker.value.replace('#','').toUpperCase() : null;
      change();
      // Preserve the wheel's pointer capture while refreshing swatch values.
      for(const button of editor.querySelectorAll('[data-styling-swatch]')){
        const key=button.dataset.stylingSwatch;button.querySelector('i').style.background=color(key);button.querySelector('small').textContent=palette()[key]||'Automatic';
      }
      editor.querySelector('.styling-palette-bar').style.background=`linear-gradient(90deg,${color('shadow')},${color('base')},${color('highlight')},${color('accent')})`;
    };
    picker.addEventListener('input',update);picker.addEventListener('accent-preview',update);
    editor.querySelector('[data-styling-auto]').addEventListener('click',()=>{current().palette[active]=null;render();change();});
    for(const button of editor.querySelectorAll('[data-styling-save]'))button.addEventListener('click',()=>{
      const input=editor.querySelector('[data-styling-name]'),name=input.value.trim();if(!name){input.focus();return;}
      const library=button.dataset.stylingSave==='color'?state.colors:state.saved;
      const limit=button.dataset.stylingSave==='color'?100:19;
      if(!Object.hasOwn(library,name)&&Object.keys(library).length>=limit){editor.querySelector('[data-styling-library-status]').textContent=`Save up to ${limit} entries in this library.`;return;}
      library[name]=button.dataset.stylingSave==='color'?color(active):structuredClone(palette());render();change();
      editor.querySelector('[data-styling-library-status]').textContent=`Saved “${name}”. It is available in Palette source for every element.`;
    });
    render();
    if(editor.dataset.solidOnly)editor.querySelector('[data-styling-save="palette"]').hidden=true;
  }
}
initializeStyling();
document.addEventListener('welcome:panel-loaded',event=>initializeStyling(event.target));

// Apply the approved compact summary lettering to static and dynamically added menus.
function standardizeDashboardHeadings(scope=document) {
  for(const details of scope.querySelectorAll('main#configuration details:not(.server-select)')){
    const summary=details.querySelector(':scope > summary');
    if(!summary||summary.dataset.standardHeading||summary.classList.contains('button'))continue;
    details.classList.add('dashboard-disclosure');
    const label=summary.querySelector(':scope > span')||summary;
    if(label.querySelector('img')){summary.dataset.standardHeading='true';continue;}
    const node=[...label.childNodes].find(node=>node.nodeType===Node.TEXT_NODE&&node.textContent.trim());
    if(!node)continue;
    const text=node.textContent.trim();if(text.length>80)continue;
    const image=document.createElement('img');image.className='disclosure-lettering';image.alt=text;
    image.src='/dashboard/lettering?text='+encodeURIComponent(text);
    image.addEventListener('error',()=>{image.replaceWith(document.createTextNode(text));},{once:true});
    node.replaceWith(image);summary.dataset.standardHeading='true';
  }
}
standardizeDashboardHeadings();
const dashboardMain=document.querySelector('main#configuration');
if(dashboardMain)new MutationObserver(()=>standardizeDashboardHeadings(dashboardMain)).observe(dashboardMain,{childList:true,subtree:true});
