// Requires serve_decision_fixture.py --scenario hillford --destination 16159 --departure 2026-11-03T21:00:00+08:00.
// Scripted model + real offline references; no paid model or LTA requests.
async (page) => {
  const check=(ok,label)=>{if(!ok)throw new Error(label);};
  const errors=[],requests=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',r=>{if(r.url().endsWith('/api/chat')||r.url().endsWith('/api/action'))requests.push(r.url());});
  await page.setViewportSize({width:1440,height:900});
  await page.goto('http://127.0.0.1:8778/');
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  await page.locator('#reset').click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  await page.locator('#consent').check();
  await page.locator('#message').fill('2026年11月3日晚上九点从 The Hillford 到 Coll of Design & Engrg');
  await page.locator('#send').click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  const root=page.locator('.decision-view').first();
  check(await root.locator(':scope > .compact-corridor .compact-route').count()<=3,'At most three primary service previews');
  const direct=root.locator('.compact-route[data-service="871-D1"]').first();
  check(await direct.isVisible(),'Direct 871 is visible by default');
  check((await direct.locator('.route-chain').innerText()).startsWith('871 →'),'Complete service chain visible without opening details');
  check(await direct.locator('.duration-pill').isVisible(),'Whole-journey time beside first service heading');
  check(await direct.locator('.route-evidence').evaluate(e=>!e.open),'Verbose stops and breakdown start folded');
  check((await page.locator('.message.assistant').first().boundingBox()).height<850,'Default answer fits a compact desktop view');
  check(await page.locator('.intro').isHidden(),'Large introduction no longer occupies conversation space');
  for(const width of [1440,390,320]) {
    await page.setViewportSize({width,height:900});
    check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'No default overflow '+width);
    await page.screenshot({path:`output/playwright/compact-default-${width}.png`,fullPage:true});
  }
  const more=root.locator(':scope > .more-connections');
  await more.locator(':scope > summary').click();
  const different=root.locator('.compact-route[data-service="157-D2"]').first();
  check((await different.locator('.route-chain').innerText()).startsWith('157 → 41 →'),'157 retained for a different supported connection');
  const response=page.waitForResponse(r=>r.url().endsWith('/api/action'));
  await direct.getByRole('button',{name:'展开 871 路 的后续走法',exact:true}).click();
  const expanded=await (await response).json();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check(expanded.model_requests===0,'Expanding a decision node makes no model request');
  check(await direct.locator('.nested-tree').count()>0,'Child decisions render as a nested tree');
  check(await direct.locator('.expand-panel .tree-caption').count()===0,'Expanded node omits repeated introduction');
  const count=requests.length;
  const toggle=direct.getByRole('button',{name:'展开 871 路 的后续走法',exact:true}).first();
  await toggle.click(); await toggle.click();
  check(requests.length===count,'Reopening reuses loaded branches');
  await direct.locator(':scope > .tree-next > .route-evidence > summary').click();
  check((await direct.locator(':scope > .tree-next > .route-evidence').innerText()).includes('上车延误'),'Original time breakdown remains available');
  for(const width of [1440,390,320]) {
    await page.setViewportSize({width,height:900});
    check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'No expanded overflow '+width);
  }
  check(errors.length===0,JSON.stringify(errors));
  return {passed:true,widths:[1440,390,320],realModelRequests:0,compactPreview:true,other157Connections:true,pageErrors:errors};
}
