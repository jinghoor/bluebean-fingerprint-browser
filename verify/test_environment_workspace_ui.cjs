// DSH page journey backed only by the disposable fixture profile.
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {spawn}=require('node:child_process');const assert=require('node:assert/strict');
const {chromium,request}=require(process.env.BLUEBEAN_TEST_PLAYWRIGHT||'C:/Users/Administrator/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const ROOT=path.resolve(__dirname,'..');
const hasProxyWorker=fs.existsSync(path.join(ROOT,'build','BlueBeanProxy.exe'));
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'bluebean-workspace-ui-')),info=path.join(temp,'server.json');
 const child=spawn('python',[path.join(__dirname,'env_management_server.py'),info],{cwd:ROOT,windowsHide:true,stdio:['ignore','pipe','pipe']});
 let browser,api,fixture;const errors=[];
 try{
  for(let i=0;i<100&&!fs.existsSync(info);i++)await sleep(50);
  fixture=JSON.parse(fs.readFileSync(info,'utf8'));
  const base='http://127.0.0.1:'+fixture.port;
  api=await request.newContext({extraHTTPHeaders:{Authorization:'Bearer isolated-tests'}});
  browser=await chromium.launch({executablePath:process.env.BLUEBEAN_TEST_CHROME||'E:/chromium/src/out/Release-pgo/chrome.exe',headless:true,args:['--no-first-run','--disable-extensions']});
  let page=await browser.newPage({viewport:{width:1280,height:1000}});page.on('pageerror',e=>errors.push(e.message));await page.context().addInitScript(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:async value=>{window.fixtureClipboard=value;}}}));
  const evidence=path.join(ROOT,'.work/env-workspace-v3');fs.mkdirSync(evidence,{recursive:true});
  await page.route('**/api/**',route=>{
   const endpoint=new URL(route.request().url()).pathname;
   const isolatedInit=process.env.BLUEBEAN_TEST_DSH_STATE&&
    ['/api/workspace/initializeDefault','/api/session/create','/api/settings/mutate'].includes(endpoint);
   return isolatedInit||/\/(describe|list|inventory|syncInspectManifest|modelCatalog|catalog|listProviders)$/.test(endpoint)
    ?route.continue():route.fulfill({json:{ok:false,error:'Isolated test blocked'}});
  });
  await page.route('**/plugins/**',async route=>{if(new URL(route.request().url()).pathname.endsWith('/events'))return route.abort();const res=await route.fetch(),body=await res.text();return body.includes("id: 'lan-seats'")?route.fulfill({response:res,body:fs.readFileSync(path.join(ROOT,'lan_seats/lib/client.js'),'utf8')}):route.fulfill({response:res});});
  let multiActivity=null;
  await page.route('http://127.0.0.1:8799/**',async route=>{const u=new URL(route.request().url());if(u.pathname==='/v1/lan/manage/status')return route.fulfill({json:{ok:true,live_status:'ready',active:'fb-020',active_session:'fb-020',states:{'fb-008':{state:'running',label:'运行中',running:true,network:'unchecked'},'fb-012':{state:'network-error',label:'网络异常',running:true,network_warning:true},'fb-020':multiActivity||{state:'agent-complete',label:'Agent 操作完成',running:true}}}});if(u.pathname.startsWith('/v1/lan/manage/')){const res=await api.post(base+u.pathname,{data:route.request().postDataJSON()||{}});return route.fulfill({response:res});}return route.fulfill({json:{ok:true,envs:[],active:'',scope_env_ids:[]}});});
  // No connection to a real account or extension is needed to check tab changes.
  const addonOps=[];
  await page.route('**/bluebean/addons',async route=>{
    const input=route.request().postDataJSON();
    addonOps.push(input.op);
    if(input.op!=='list')return route.fulfill({status:403,json:{ok:false}});
    const entry={key:'skill:host:sample',kind:'skill',source:'bundled',status:'enabled',
      enabled:true,name:'workspace-test',description:'Isolated workspace fixture',related:[]};
    return route.fulfill({json:{ok:true,items:[entry],revision:'sample',errors:[],connected:false,envs:[]}});
  });
  const dsh=JSON.parse(fs.readFileSync(process.env.BLUEBEAN_TEST_DSH_STATE||path.join(ROOT,'.dsh-web.json'),'utf8')).url;
  await page.goto(dsh);
  const preview=page.getByRole('button',{name:'继续',exact:true});
  const environmentEntry=page.getByText('我的环境',{exact:true});
  await environmentEntry.waitFor();
  try {
    await environmentEntry.click({timeout:10000,noWaitAfter:true});
  } catch (error) {
    if(!await preview.isVisible())throw error;
    await preview.click();
    await environmentEntry.click();
  }
  const sidebar = page;
  const popup = () => sidebar.context().pages().find(win => win !== sidebar && !win.isClosed());
  for (let i = 0; i < 100 && !popup(); ++i) await sleep(50);
  page = popup();
  assert(page, 'My Environments should open in a separate window');
  page.on('pageerror', e => errors.push(e.message));
  page.setDefaultTimeout(12000);
  await page.locator('.bw-window[data-window=true]').waitFor();
  assert.equal(await sidebar.locator('.lm-workspace').count(), 0);
  await page.setViewportSize({width:1280,height:870});
  await page.locator('.lm-row').first().waitFor();
  const workspace=page.locator('.lm-workspace');
  // The sidebar owns React. Application dialogs and menus live in the popup.
  const button = name => page.getByRole('button',{name,exact:true});
  const chromeUA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 BlueBean/'+'A'.repeat(32);
  let reportedUA=chromeUA;
  const fingerprintURL='http://127.0.0.1:8799/v1/lan/manage/fingerprint';
  const fingerprintFixture=route=>route.fulfill({json:{ok:true,env_id:'fb-020',source:'runtime',runtime:{available:true},
    browser:{product:'蓝豆指纹浏览器',kernel:'Chromium',kernel_version:'158.0.0.0',platform:'Win32',os:'Windows',user_agent:reportedUA}}});
  await sidebar.route(fingerprintURL,fingerprintFixture);
  await page.locator('[data-env="fb-020"] .bw-env-name').click();
  await button('浏览器与指纹').click();
  await page.locator('.lm-destinations button').filter({hasText:'指纹信息'}).click();
  const uaHeading=page.locator('.lm-ua-heading');
  await uaHeading.getByText('Chrome 158 · Windows',{exact:true}).waitFor();
  assert.equal(await page.locator('.lm-ua-detail').count(),0);
  await button('查看完整 UA').click();
  assert.equal(await page.locator('.lm-ua-detail code').textContent(),chromeUA);
  await button('复制 UA').click();
  await uaHeading.getByText('已复制',{exact:true}).waitFor();
  assert.equal(await page.evaluate(()=>window.fixtureClipboard),chromeUA);
  await button('收起完整 UA').click();
  assert.equal(await button('查看完整 UA').getAttribute('aria-expanded'),'false');
  reportedUA='CustomClient/1.0';
  await button('刷新指纹').click();
  await page.getByText(reportedUA,{exact:true}).waitFor();
  assert.equal(await uaHeading.count(),0);
  await button('返回上一级').click();
  await page.locator('[data-environment-detail="fb-020"]').waitFor();
  await button('返回上一级').click();
  await page.locator('.lm-row').first().waitFor();
  await sidebar.unroute(fingerprintURL,fingerprintFixture);
  const choose = async (control, name) => {
    // Scroll the editor first. Scrolling it after the menu opens dismisses the popover.
    await control.scrollIntoViewIfNeeded();
    await control.evaluate(el=>new Promise(resolve=>{
      const w=el.ownerDocument.defaultView;
      w.requestAnimationFrame(()=>w.requestAnimationFrame(()=>resolve()));
    }));
    await control.click();
    await page.getByRole('option',{name,exact:typeof name === 'string'}).click();
  };
  const openTab = async name => {
    await page.getByRole('tab',{name,exact:true}).click();
    await page.locator('.lm-tabs button[aria-selected=true]').filter({hasText:name}).waitFor();
  };
  await openTab('拓展插件');
  await page.locator('.ba-card[aria-label="workspace-test"]').waitFor();
  await page.keyboard.press('Control+k');
  assert.equal(await page.evaluate(()=>document.activeElement.getAttribute('aria-label')),'搜索插件');
  await page.keyboard.type('does-not-exist');
  await page.getByText('没有匹配的插件').waitFor();
  await page.keyboard.press('Escape');
  await page.locator('.ba-card[aria-label="workspace-test"]').waitFor();
  await openTab('账号库');
  await button('添加账号').first().waitFor();
  await openTab('代理库');
  await button('添加代理').first().waitFor();
  await openTab('环境');
  const listReads=addonOps.length;
  const createGroup = async (name, parent) => {
    if (parent) {
      await button('管理分组 · '+parent).click();
      await button('新建二级分组').click();
    } else {
      await page.locator('.bw-groups-label [aria-label="新建分组"]').click();
    }
    await page.getByLabel('分组名称').fill(name);
    await button('创建分组').click();
    await page.locator('.bw-group-label').filter({hasText:name}).waitFor();
    await button('全部环境').click();
  };
  await createGroup('批量维护组');
  await createGroup('海外运营','批量维护组');
  const subGroup=workspace.locator('.bw-branch[data-depth="2"]');
  await subGroup.waitFor();
  await button('分组管理').click();
  await button('全部折叠').click();
  await subGroup.waitFor({state:'hidden'});
  await button('分组管理').click();
  await button('全部展开').click();
  await subGroup.waitFor();
  const search=workspace.getByRole('searchbox',{name:'搜索环境'});
  await search.fill('FB-012');
  assert.deepEqual(await workspace.locator('.lm-row').evaluateAll(rows=>rows.map(row=>row.dataset.env)),['fb-012']);
  await search.clear();
  const dragSource=workspace.locator('.lm-row[data-env=fb-020] .bw-grip');
  const dragTarget=workspace.locator('.lm-row[data-env=fb-008]');
  await dragSource.dragTo(dragTarget,{targetPosition:{x:65,y:5}});
  await workspace.locator('.lm-toast').filter({hasText:'已保存排序'}).waitFor({timeout:7000});
  assert.deepEqual(await workspace.locator('.lm-row').evaluateAll(rows=>rows.map(row=>row.dataset.env)),['fb-020','fb-008','fb-012']);
  assert.equal(await workspace.locator('[data-drop],[data-dragging=true]').count(),0);
  const networkRow=workspace.locator('.lm-row[data-env=fb-012] .bw-env-name');
  await networkRow.click();
  await workspace.getByRole('button',{name:'网络',exact:true}).click();
  await workspace.getByRole('heading',{name:'环境启动检测',exact:true}).waitFor();
  await workspace.getByRole('heading',{name:'手动代理检测',exact:true}).waitFor();
  await workspace.getByRole('button',{name:'修改代理设置',exact:true}).click();
  await workspace.locator('form[data-editor-section=network]').waitFor();
  await workspace.getByRole('button',{name:'返回上一级',exact:true}).click();
  await workspace.getByRole('heading',{name:'手动代理检测',exact:true}).waitFor();
  await workspace.getByRole('button',{name:'返回上一级',exact:true}).click();
  await networkRow.waitFor();
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'});
  await workspace.evaluate(el=>{el.style.width='480px';el.style.setProperty('--dsw-alias-bg-base','#14171c');});
  const darkNarrow=await workspace.evaluate(el=>{
    const row=el.querySelector('.lm-row'),name=row.querySelector('.bw-env-name'),status=row.querySelector('.bw-row-state'),action=row.querySelector('.bw-row-actions');
    return {background:getComputedStyle(el).backgroundColor,statusBelow:status.getBoundingClientRect().top>name.getBoundingClientRect().top,
      openInside:action.getBoundingClientRect().right<=el.getBoundingClientRect().right,animation:getComputedStyle(row).animationName};
  });
  assert.deepEqual(darkNarrow,{background:'rgb(20, 23, 28)',statusBelow:true,openInside:true,animation:'none'});
  await workspace.evaluate(el=>{el.style.width='';el.style.removeProperty('--dsw-alias-bg-base');});
  await page.emulateMedia({colorScheme:null,reducedMotion:null});
  assert.equal(await page.locator('.lm-row').count(),3);
  assert.equal(await page.locator('.lm-row .bw-env-name').count(),3);
  await page.locator('.lm-row[data-env="fb-020"] .lan-env-sidebar-dot[data-state="agent-complete"]').waitFor();
  assert.equal(await page.locator('.lm-row[data-env="fb-020"] .lan-current-badge').textContent(),'当前');
  assert.equal(await page.locator('.lm-row[data-env="fb-008"] .lan-env-sidebar-dot[data-state="running"]').count(),1);
  assert.equal(await page.locator('.lm-row[data-env="fb-012"] .lan-env-sidebar-dot[data-state="network-error"]').count(),1);
  await page.screenshot({path:path.join(evidence,'workspace-list.png'),animations:'disabled'});
  const multiRow=page.locator('.lm-row[data-env="fb-020"]'),multiHeight=(await multiRow.boundingBox()).height;
  multiActivity={state:'agent-running',label:'Agent 正在操作',running:true,agent_active_count:3,agent_completed_count:1,agent_failed_count:1,agent_warning:true,network_warning:true};
  await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await multiRow.locator('.lan-env-sidebar-dot[data-state="agent-running"]').waitFor();
  assert.match(await multiRow.locator('.lan-runtime-indicator').getAttribute('data-tip'),/3 项进行中，1 项完成，1 项失败/);
  assert.equal((await multiRow.boundingBox()).height,multiHeight,'multi-operation summaries must preserve row height');
  await page.screenshot({path:path.join(evidence,'multi-operation-list.png'),animations:'disabled'});
  multiActivity=null;
  await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await multiRow.locator('.lan-env-sidebar-dot[data-state="agent-complete"]').waitFor();

  for(const width of [1280,800]){
   await page.setViewportSize({width,height:1000});
   const geometry=await page.locator('.lm-row[data-env="fb-020"]').evaluate(row=>{
    const name=row.querySelector('.bw-env-name'),original=name.textContent;
    const measure=()=>({badgeInside:row.querySelector('.lan-current-badge').getBoundingClientRect().right<=row.querySelector('.bw-identity').getBoundingClientRect().right+1,dot:row.querySelector('.lan-env-sidebar-dot').getBoundingClientRect().x,height:row.getBoundingClientRect().height});
    name.textContent='短';const short=measure();name.textContent='Facebook美国跨境运营环境LongEnvironmentName'.repeat(8);const long=measure(),truncated=name.scrollWidth>name.clientWidth;name.textContent=original;return{short,long,truncated};
   });
   assert.deepEqual(geometry.short,geometry.long,'environment name length must not displace current/status columns at '+width);
   assert.ok(geometry.long.badgeInside && geometry.truncated);
  }
  await page.setViewportSize({width:1280,height:1000});
  const longName=page.locator('.lm-row[data-env="fb-020"] .bw-env-name'),originalName=await longName.textContent();
  await longName.evaluate(el=>{el.textContent='Facebook美国跨境运营环境 · 这是一个很长很长的环境名称';});
  await page.screenshot({path:path.join(evidence,'long-names-list.png'),animations:'disabled'});
  await longName.evaluate((el,text)=>{el.textContent=text;},originalName);

  // Create a real environment through the editor and associate its proxy probe.
  await page.getByRole('button',{name:'新建环境',exact:true}).click();
  await page.locator('[name="display_name"]').fill('跨境运营验收环境');
  await choose(page.locator('[name="group"]'),/海外运营/);
  await page.locator('[name="tags"]').fill('验收,社媒');
  const createdId=await page.locator('[data-env-id]').getAttribute('data-env-id');
  await page.getByRole('button',{name:'平台账号',exact:true}).click();
  await button('添加账号').click();
  const newAccount=page.locator('.lm-account-edit').last();
  const platformField=newAccount.locator('[name="account.platform_id"]');
  const available=(await(await api.post(base+'/v1/lan/manage/list',{data:{}})).json()).platforms;
  assert.equal(available.length,18,'all preset platforms including custom should be available');
  for(const {id,name,category} of available){
   await choose(platformField,category+' · '+name);
   const icon=newAccount.locator('.lm-platform-control img');
   assert.equal(await icon.getAttribute('data-platform-icon'),id);
   assert.ok((await icon.getAttribute('src')).startsWith('data:image/svg+xml'),'platform icons should be local, without network requests');
   await icon.evaluate(img=>img.decode());
  }
  await choose(platformField,'社交媒体 · Instagram');
  await page.screenshot({path:path.join(evidence,'new-environment-platform-icons.png'),animations:'disabled'});
  await newAccount.getByRole('button',{name:'移除此条',exact:true}).click();
  await page.getByRole('button',{name:'网络代理',exact:true}).click();
  await page.getByLabel('启用落地代理').check();
  await choose(page.getByLabel('落地协议'),'HTTP');
  await page.locator('[name="proxy.host"]').fill('127.0.0.1');
  await page.locator('[name="proxy.port"]').fill('8899');
  await page.locator('[name="expected_exit_ip"]').fill('203.0.113.10');
  await page.getByRole('button',{name:'测试完整链路',exact:true}).click();
  await page.locator('.lm-enter [role="status"]').filter({hasText:'最终出口：203.0.113.10 · 通过'}).waitFor();
  await page.getByRole('button',{name:'保存环境',exact:true}).click();
  await page.locator('[data-environment-detail="'+createdId+'"]').waitFor();
  let created;
  for(let i=0;i<20&&!created?.proxy_test;i++){await sleep(50);created=(await(await api.post(base+'/v1/lan/manage/list',{data:{}})).json()).envs.find(e=>e.env_id===createdId);}
  assert.equal(created.proxy,'http://127.0.0.1:8899');
  assert.equal(created.proxy_test.status,'success');
  assert.equal(created.proxy_route.landing,true);
  assert.equal(created.proxy_route.transit,false);

  await button('账号').click();
  const selectedEnv=createdId;
  await page.getByRole('button',{name:'＋ 添加账号',exact:true}).click();
  const platform=page.locator('[name="account.platform_id"]');await choose(platform.last(),'社交媒体 · Facebook');
  await page.locator('.lm-platform-control img[data-platform-icon="facebook"]').evaluate(img=>img.decode());
  await page.locator('[name="account.login"]').last().fill('social@example.test');
  await page.locator('[name="account.username"]').last().fill('social nickname');
  await page.locator('[name="account.password"]').last().fill('fixture-social-secret');
  await page.locator('[name="account.otp_secret"]').last().fill('JBSWY3DPEHPK3PXP');
  await page.getByRole('button',{name:'＋ 继续添加账号'}).click();
  await choose(platform.last(),'社交媒体 · Facebook');await page.locator('[name="account.login"]').last().fill('second-social@example.test');
  await page.getByRole('button',{name:'＋ 继续添加账号'}).click();
  await choose(platform.last(),'跨境电商 · Amazon');await page.locator('[name="account.login"]').last().fill('seller@example.test');
  await page.locator('[name="account.password"]').last().fill('fixture-seller-secret');
  await page.getByRole('button',{name:'保存全部账号'}).click();
  await page.locator('[data-account]').filter({has:page.getByText('social@example.test',{exact:true})}).waitFor();
  await page.locator('[data-account]').filter({hasText:'second-social@example.test'}).waitFor();
  await page.locator('[data-account]').filter({hasText:'seller@example.test'}).waitFor();
  const longLogin=page.locator('[data-account]').filter({hasText:'second-social@example.test'});
  assert.equal(await longLogin.getByRole('button',{name:'复制 Facebook 登录账号',exact:true}).count(),1);
  await longLogin.getByRole('button',{name:'复制 Facebook 登录账号',exact:true}).click();
  assert.equal(await page.evaluate(()=>window.fixtureClipboard),'second-social@example.test');
  const loginValue=longLogin.locator('.lm-account-login-value');
  assert.equal(await loginValue.textContent(),'second-social@example.test');
  assert.ok(await loginValue.evaluate(el=>getComputedStyle(el).overflowWrap==='anywhere'||getComputedStyle(el).wordBreak==='break-word'));
  const firstAccount=page.locator('[data-account]').filter({has:page.getByText('social@example.test',{exact:true})});
  await firstAccount.locator('img[data-platform-icon="facebook"]').evaluate(img=>img.decode());
  await firstAccount.getByRole('button',{name:'账号详情',exact:true}).click();
  await page.getByRole('dialog',{name:'账号详情',exact:true}).locator('img[data-platform-icon="facebook"]').evaluate(img=>img.decode());
  const credentialDialog=page.getByRole('dialog',{name:'账号详情',exact:true});
  await credentialDialog.locator('.lm-otp-code').filter({hasText:/^\d{6}$/}).waitFor();
  assert.equal(await credentialDialog.locator('[data-password-value]').textContent(),'••••••••');
  assert.equal(await credentialDialog.getByRole('button',{name:'复制密码',exact:true}).isDisabled(),true);
  await credentialDialog.getByRole('button',{name:'查看密码',exact:true}).click();
  await credentialDialog.locator('[data-password-value]').filter({hasText:'fixture-social-secret'}).waitFor();
  assert.match(await credentialDialog.locator('.lm-otp-code').textContent(),/^\d{6}$/,'password and 2FA are independent');
  await credentialDialog.getByRole('button',{name:'隐藏密码',exact:true}).click();
  assert.equal(await credentialDialog.locator('[data-password-value]').textContent(),'••••••••');
  await page.screenshot({path:path.join(evidence,'account-credentials.png'),animations:'disabled'});
  await page.getByRole('button',{name:'编辑账号资料',exact:true}).click();
  await page.getByRole('dialog',{name:'编辑账号',exact:true}).locator('.lm-platform-control img[data-platform-icon="facebook"]').evaluate(img=>img.decode());
  await page.locator('[name="account.label"]').last().fill('日常运营主账号');
  await choose(page.getByRole('combobox',{name:'密码（已保存）操作'}),'清除');
  await button('保存修改').click();
  const changeAccount=page.getByRole('dialog',{name:'确认修改账号',exact:true});
  await changeAccount.getByText('跨境运营验收环境',{exact:true}).first().waitFor();
  await changeAccount.getByRole('button',{name:'保存修改'}).click();
  await page.locator('[data-account]').filter({hasText:'日常运营主账号'}).waitFor();
  await page.locator('.lan-manager').evaluate(el=>el.style.width='480px');
  assert.equal(await page.locator('.lan-manager').evaluate(el=>el.scrollWidth>el.clientWidth+1),false);
  await page.screenshot({path:path.join(evidence,'workspace-accounts-480.png'),animations:'disabled'});
  await page.locator('.lan-manager').evaluate(el=>el.style.width='');
  const persisted=(await(await api.post(base+'/v1/lan/manage/accounts',{data:{env_id:selectedEnv}})).json()).accounts;
  assert.equal(persisted.length,3);assert.equal(new Set(persisted.map(a=>a.session_env_id)).size,3);
  assert.equal(persisted.find(a=>a.login==='social@example.test').has_otp,true);
  assert.equal(persisted.find(a=>a.login==='social@example.test').has_password,false);
  assert.equal(persisted.find(a=>a.login==='social@example.test').label,'日常运营主账号');
  const cipher=fs.readFileSync(path.join(fixture.profile,'env-accounts-v2.dpapi.json'),'utf8');
  for(const secret of ['fixture-social-secret','fixture-seller-secret','JBSWY3DPEHPK3PXP'])assert.ok(!cipher.includes(secret));

  // Bulk maintenance and configuration-only backup/restore keep account data separate.
  assert.equal(addonOps.length,listReads,'The hidden plugin tab must not poll');
  await openTab('拓展插件');
  await page.locator('.ba-card[aria-label="workspace-test"]').waitFor();
  assert(addonOps.length>listReads && addonOps.every(op=>op==='list'));
  await openTab('环境');
  const newRow=page.locator('.lm-row[data-env="'+createdId+'"]');
  await newRow.locator('input[type=checkbox]').check();
  await page.getByRole('button',{name:'批量操作',exact:true}).click();
  await choose(page.getByRole('combobox',{name:'目标分组'}),'批量维护组');
  await page.getByRole('button',{name:'设置分组',exact:true}).click();
  await page.getByRole('button',{name:'关闭批量操作',exact:true}).click();
  await page.getByRole('tab',{name:'备份与恢复',exact:true}).click();
  await page.getByRole('button',{name:'环境配置备份',exact:true}).click();
  const [backupDownload]=await Promise.all([page.waitForEvent('download'),page.getByRole('button',{name:'备份并导出配置',exact:true}).click()]);
  const backupDocument=JSON.parse(fs.readFileSync(await backupDownload.path(),'utf8'));
  assert.ok(backupDocument.envs.some(e=>e.env_id===createdId&&e.group==='批量维护组'));
  assert.ok(!JSON.stringify(backupDocument).includes('fixture-seller-secret'));
  const savedFile=path.join(temp,'environment-backup.json');fs.writeFileSync(savedFile,JSON.stringify(backupDocument));
  const current=(await(await api.post(base+'/v1/lan/manage/list',{data:{}})).json()).envs.find(e=>e.env_id===createdId);
  await api.post(base+'/v1/lan/manage/save',{data:{...current,group:'临时修改',revision:current.revision}});
  const importText=async (title,content)=>{
    await button(title).click();
    const dialog=page.getByRole('dialog',{name:title,exact:true});
    await dialog.getByLabel('文件内容').fill(content);
    await dialog.getByRole('button',{name:'读取内容'}).click();
  };
  await importText('选择配置备份文件',fs.readFileSync(savedFile,'utf8'));
  const restoreDialog=page.getByRole('dialog',{name:'确认恢复内容',exact:true});
  await restoreDialog.waitFor();
  await restoreDialog.getByRole('checkbox',{name:/跨境运营验收环境/}).check();
  await restoreDialog.getByRole('button',{name:'恢复所选环境',exact:true}).click();
  await restoreDialog.waitFor({state:'hidden'});
  assert.equal((await(await api.post(base+'/v1/lan/manage/list',{data:{}})).json()).envs.find(e=>e.env_id===createdId).group,'批量维护组');

  // Proxy batch detection runs against a bounded, disposable test probe.
  await page.getByRole('button',{name:'返回上一级',exact:true}).click();
  await openTab('代理库');
  await button('代理检测').click();
  await page.getByRole('button',{name:'测试全部代理',exact:true}).click();
  await page.getByText(/检测完成 · 1\/1/).waitFor({timeout:10000});
  await page.getByText(/延迟 42 ms/).waitFor();
  await page.getByText(/测试城市/).waitFor();
  await page.getByRole('button',{name:'修改设置',exact:true}).first().click();
  await page.locator('[data-editor-section="network"]').waitFor();
  await page.getByRole('button',{name:'平台账号',exact:true}).click();
  await button('添加账号').click();
  const editAccount=page.locator('.lm-account-edit').last();
  await choose(editAccount.locator('[name="account.platform_id"]'),'社交媒体 · Instagram');
  await editAccount.locator('.lm-platform-control img[data-platform-icon="instagram"]').evaluate(img=>img.decode());
  await page.screenshot({path:path.join(evidence,'edit-environment-platform-icons.png'),animations:'disabled'});
  await editAccount.getByRole('button',{name:'移除此条',exact:true}).click();
  await page.getByRole('button',{name:'返回上一级',exact:true}).click();
  await page.getByRole('heading',{name:'代理检测结果',exact:true}).waitFor();
  await page.getByRole('button',{name:'返回上一级',exact:true}).click();
  assert.equal(await page.getByRole('tab',{name:'代理库',exact:true}).getAttribute('aria-selected'),'true');
  if(hasProxyWorker){
   await page.getByRole('button',{name:'节点库',exact:true}).click();
   await page.getByRole('button',{name:'添加订阅或节点',exact:true}).click();
   await page.getByLabel('来源名称').fill('订阅验收');
   await choose(page.getByLabel('导入方式'),'粘贴内容或选择文件');
   await importText('导入 YAML / TXT','proxies: [{name: UI-Transit, type: socks5, server: 127.0.0.1, port: 18899}]');
   await page.getByRole('button',{name:'导入节点',exact:true}).click();
   await page.getByText('已导入 1 个节点',{exact:true}).waitFor();
   const library=(await(await api.post(base+'/v1/lan/manage/proxy-library',{data:{}})).json());
   assert.equal(library.nodes.length,1);
   const [node]=library.nodes;
   await page.getByRole('button',{name:'关闭节点库',exact:true}).click();
   await openTab('环境');
   await button('新建环境').click();
   const draft=page.getByRole('button',{name:'放弃草稿并新建',exact:true});
   await draft.or(page.locator('[name="display_name"]')).first().waitFor();
   if(await draft.isVisible())await draft.click();
   await page.locator('[name="display_name"]').fill('双跳代理验收');
   const chainEnv=await page.locator('[data-env-id]').getAttribute('data-env-id');
   await page.getByRole('button',{name:'网络代理',exact:true}).click();
   await page.getByLabel('启用中转节点').check();
   await choose(page.getByLabel('中转节点',{exact:true}),/UI-Transit/);
   await page.getByLabel('启用落地代理').check();
   await choose(page.getByLabel('落地协议'),'SOCKS5');
   await page.locator('[name="proxy.host"]').fill('127.0.0.1');
   await page.locator('[name="proxy.port"]').fill('18898');
   await page.getByRole('button',{name:'测试中转',exact:true}).click();
   await page.getByRole('status').filter({hasText:'中转出口：203.0.113.10'}).waitFor();
   await page.getByRole('button',{name:'测试完整链路',exact:true}).click();
   await page.getByRole('status').filter({hasText:'最终出口：203.0.113.10'}).waitFor();
   await page.getByRole('button',{name:'保存环境',exact:true}).click();
   await page.locator('[data-environment-detail="'+chainEnv+'"]').waitFor();
   const state=(await(await api.post(base+'/v1/lan/manage/list',{data:{}})).json());
   const chained=state.envs.find(env=>env.env_id===chainEnv);
   assert.equal(chained.proxy_route.node_id,node.id);
   assert.equal(chained.proxy_route.transit,true);
   assert.equal(chained.proxy_route.landing,true);
   assert.equal(chained.proxy_fields.scheme,'socks5');
   assert.match(chained.proxy,/^socks5:\/\/127\.0\.0\.1:\d+$/);

   await page.getByRole('button',{name:'返回上一级',exact:true}).click();
   await page.locator('.lm-row[data-env="fb-012"] .bw-env-name').click();
   await page.getByRole('button',{name:'环境设置',exact:true}).click();
   await page.getByRole('button',{name:'网络代理',exact:true}).click();
   const enableTransit=page.getByLabel('启用中转节点');
   assert.equal(await enableTransit.isChecked(),false);
   await enableTransit.check();
   const sharedNodes=page.getByLabel('中转节点',{exact:true});
   await choose(sharedNodes,/UI-Transit/);
   assert.match(await sharedNodes.innerText(),/UI-Transit/);
  }
  assert.deepEqual(errors,[]);
  console.log('PASS detached workspace, add-on tab switching, encrypted accounts, proxies, bulk update and restore on an isolated profile.');
 }finally{
  if(browser)await browser.close();
  if(api)await api.dispose();
  if(fixture&&hasProxyWorker){
   await request.newContext().then(async control=>{
    try{await control.post('http://127.0.0.1:'+fixture.port+'/__test/control',{data:{stop_relays:true}});}
    finally{await control.dispose();}
   }).catch(()=>{});
  }
  child.kill();
  if (path.dirname(fs.realpathSync(temp))!==fs.realpathSync(os.tmpdir())) throw Error('Unexpected test directory');
  fs.rmSync(temp,{recursive:true,force:true});
 }
})().catch(e=>{console.error(e);process.exitCode=1;});
