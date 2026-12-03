"use strict";

// Progressive enhancement: all fields remain usable without JavaScript.
document.querySelectorAll("[data-role-scope-picker]").forEach((picker) => {
  const form = picker.closest("form");
  const update = () => {
    form.querySelectorAll("[data-role-scope-target]").forEach((group) => {
      group.hidden = group.dataset.roleScopeTarget !== picker.value;
    });
  };
  picker.addEventListener("change", update);
  update();
});

document.querySelectorAll("[data-role-editor]").forEach((editor) => {
  const form = editor.querySelector("form");
  const input = form.querySelector('[name="role_menu"]');
  const lookups = JSON.parse(editor.dataset.lookups);
  let state = JSON.parse(input.value), page = 0, timer, requestNumber = 0;
  const status = editor.querySelector("[data-role-editor-status]");
  const escape = (v) => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const id = () => crypto.randomUUID().replaceAll("-", "");
  const blankChoice = () => ({id:id(),emoji:"✨",label:"",role:0,description:""});
  function put(path, value) {
    const keys = path.split("."); let cursor = state;
    keys.slice(0,-1).forEach(key => { if (cursor[key] == null) cursor[key] = {}; cursor = cursor[key]; });
    cursor[keys.at(-1)] = value;
  }
  function collect() {
    const values = new FormData(form);
    for (const [name, raw] of values) {
      if (!name.startsWith("menu.")) continue;
      const path = name.slice(5), key = path.split(".").at(-1);
      if (["required_roles","blocked_roles"].includes(key)) put(path, values.getAll(name).filter(Boolean));
      else if (["single","enabled","exclude_bots","header_frame","footer_frame"].includes(key)) put(path, raw === "true");
      else if (["role","channel"].includes(key)) put(path, raw || "0");
      else if (key.endsWith("line_layout") || ["line_layout","line_finish"].includes(key)) put(path,["inherit","match", ""].includes(raw)?null:raw);
      else if (key.endsWith("color") && key !== "color") put(path,raw||null);
      else if (!["palette","palette_name","saved_color_name","saved_color_value","library"].includes(path.split(".")[0])) put(path,raw);
    }
    for (const kind of ["header","footer"]) {
      const palette = state.appearance[kind+"_palette"];
      if (palette && !Object.values(palette).some(Boolean)) state.appearance[kind+"_palette"] = null;
    }
    input.value = JSON.stringify(state);
  }
  async function preview() {
    collect(); const sequence = ++requestNumber;
    status.textContent = "Updating preview…";
    try {
      const body = new URLSearchParams(new FormData(form)); body.set("page",String(page));
      const response = await fetch(editor.dataset.previewUrl,{method:"POST",body});
      const data = await response.json(); if (sequence !== requestNumber) return;
      if (!response.ok) throw Error(data.error || "Preview could not be updated.");
      editor.querySelector("[data-role-preview]").innerHTML = data.html;
      editor.querySelector(".role-message-preview").style.borderLeftColor = data.color;
      status.textContent = "Preview only. Save a draft or publish when ready.";
    } catch(error) { if (sequence === requestNumber) status.textContent = error.message; }
  }
  const schedule = () => { clearTimeout(timer); timer=setTimeout(preview,400); };
  function text(path,label,value="") { return `<label>${label}<input name="menu.${path}" value="${escape(value)}"></label>`; }
  function select(path,label,options,value) { return `<label>${label}<select name="menu.${path}">${options.map(([key,name])=>`<option value="${escape(key)}" ${String(key)===String(value)?"selected":""}>${escape(name)}</option>`).join("")}</select></label>`; }
  function categories(selected=0) {
    editor.querySelector("[data-role-categories]").innerHTML = state.categories.map((category,index)=>{
      const prefix=`categories.${index}`;
      return `<details name="role-categories" ${index===selected?"open":""}><summary><span>${escape(category.name||`Custom category ${index+1}`)}</span><small>${category.choices.length} choices</small></summary><div class="role-config-body"><div class="role-field-grid">${text(prefix+".name","Category title",category.name)}${select(prefix+".line_layout","Category heading layout",[["inherit","Follow default layout"],...lookups.layouts],category.line_layout||"inherit")}${select(prefix+".heading_style","Category text style",[["inherit","Follow default text style"],...lookups.styles],category.heading_style||"inherit")}<input type="hidden" name="menu.${prefix}.single" value="false"><label class="check"><input type="checkbox" name="menu.${prefix}.single" value="true" ${category.single?"checked":""}>One role at a time in this category</label></div>${category.choices.map((choice,number)=>{const path=prefix+`.choices.${number}`;const emojis=lookups.emojis.some(([key])=>key===choice.emoji)?lookups.emojis:[...lookups.emojis,[choice.emoji,choice.emoji+" | selected emoji"]];return `<section class="role-choice"><div class="role-choice-heading"><h3>Choice ${number+1}</h3><button class="button" type="button" data-role-remove-choice="${index}:${number}">Remove choice</button></div><div class="role-choice-fields">${select(path+".emoji","Emoji",emojis,choice.emoji)}${text(path+".label","Text beside emoji",choice.label)}${select(path+".role","Corresponding role",[["","Choose a server role…"],...lookups.roles],choice.role||"")}</div>${text(path+".description","Optional explanation",choice.description)}</section>`;}).join("")}<div class="setting-actions"><button class="button" type="button" data-role-add-choice="${index}">Add choice</button><button class="button" type="button" data-role-remove-category="${index}">Remove category</button></div></div></details>`;
    }).join("")+'<button class="button" type="button" data-role-add-category>Add custom category</button>';
    input.value=JSON.stringify(state);
  }
  form.addEventListener("input",schedule);
  form.addEventListener("change",event=>{
    if(event.target.name==="menu.appearance.color" && event.target.tagName==="SELECT") {
      form.querySelectorAll('input[name="menu.appearance.color"]').forEach(input=>{input.value=event.target.value;input.dispatchEvent(new Event("input",{bubbles:true}));});
    }
    schedule();
  });
  form.addEventListener("submit",collect);
  editor.addEventListener("click",event=>{
    const button=event.target.closest("button"); if(!button)return;
    if(button.hasAttribute("data-role-spoiler")){button.setAttribute("aria-expanded",button.getAttribute("aria-expanded")==="true"?"false":"true");return;}
    if(button.dataset.rolePreviewPage!==undefined){page=Number(button.dataset.rolePreviewPage);preview();return;}
    collect(); let selected=0;
    if(button.hasAttribute("data-role-add-category")){
      if(state.categories.length>=25){status.textContent="Use up to 25 categories.";return;}
      state.categories.push({id:id(),name:"",single:false,heading_style:"inherit",line_layout:null,choices:[blankChoice()]}); selected=state.categories.length-1;
    } else if(button.dataset.roleRemoveCategory!==undefined){
      if(state.categories.length<=1){status.textContent="Keep at least one category.";return;}
      selected=Number(button.dataset.roleRemoveCategory);state.categories.splice(selected,1); selected=Math.max(0,selected-1);
    } else if(button.dataset.roleAddChoice!==undefined){selected=Number(button.dataset.roleAddChoice);state.categories[selected].choices.push(blankChoice());}
    else if(button.dataset.roleRemoveChoice){const [c,i]=button.dataset.roleRemoveChoice.split(":").map(Number);selected=c;state.categories[c].choices.splice(i,1);}
    else if(button.dataset.roleRemoveImage){state[button.dataset.roleRemoveImage+"_mode"]="none";form.elements["menu."+button.dataset.roleRemoveImage+"_mode"].value="none";preview();return;}
    else if(button.hasAttribute("data-role-save-color")){
      const name=form.elements["menu.saved_color_name"].value.trim(),color=form.elements["menu.saved_color_value"].value.trim().replace(/^#/,"");
      if(!name||!/^[0-9a-f]{6}$/i.test(color)){status.textContent="Enter a name and six-digit HEX color.";return;}
      state.appearance.saved_colors[name]="#"+color.toUpperCase();const option=document.createElement("option");option.value=name;option.textContent=name+" · #"+color.toUpperCase();form.elements["menu.library.color"].append(option);editor.querySelector("[data-role-saved-colors]").textContent=Object.entries(state.appearance.saved_colors).map(([n,c])=>n+" · "+c).join(" | ");input.value=JSON.stringify(state);return;
    } else if(button.hasAttribute("data-role-apply-color")){
      const name=form.elements["menu.library.color"].value,target=form.elements["menu.library.target"].value,color=state.appearance.saved_colors[name];
      if(!color){status.textContent="Choose a saved color first.";return;}
      state.appearance[target]=target==="color"?color.slice(1):color;
      const element=form.elements["menu.appearance."+target];if(element)element.value=state.appearance[target];
      if(target==="line_color")state.appearance.line_finish=null;input.value=JSON.stringify(state);preview();return;
    } else if(button.hasAttribute("data-role-delete-color")){
      const select=form.elements["menu.library.color"];if(!select.value){status.textContent="Choose a saved color first.";return;}delete state.appearance.saved_colors[select.value];select.selectedOptions[0]?.remove();input.value=JSON.stringify(state);status.textContent="Saved color removed from this menu.";return;
    } else return;
    categories(selected);page=0;preview();
  });
  editor.querySelectorAll("[data-role-upload]").forEach(upload=>upload.addEventListener("change",async()=>{
    const file=upload.files?.[0];if(!file)return;
    if(file.size>8*1024*1024){status.textContent="Choose an image under 8 MB.";return;}
    const body=new FormData();body.set("image",file);
    try{const response=await fetch(editor.dataset.uploadUrl,{method:"POST",body});const data=await response.json();if(!response.ok)throw Error(data.error);if(upload.dataset.roleUpload==="footer_icon"){state.footer_icon=data.image;state.footer_content="icon";form.elements["menu.footer_content"].value="icon";}else{state.appearance[upload.dataset.roleUpload]=data.image;state[upload.dataset.roleUpload+"_mode"]="custom";form.elements["menu."+upload.dataset.roleUpload+"_mode"].value="custom";}input.value=JSON.stringify(state);preview();}catch(error){status.textContent=error.message;}
  }));
  preview();
});
