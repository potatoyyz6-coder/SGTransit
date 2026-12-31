// Run with playwright-cli run-code --filename after starting serve_decision_fixture.py.
// This fixture server uses a scripted model and real local historical tools, never DeepSeek.
async (page) => {
  const check=(ok,label)=>{if(!ok)throw new Error(label);};
  const errors=[],requests=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if(r.url().includes('/api/chat')||r.url().includes('/api/action'))requests.push(r.postDataJSON());});
  await page.goto('http://127.0.0.1:8779/');
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  await page.locator('#reset').click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check(requests.length===0,'No automatic request');
  await page.locator('#message').fill('今天十点从 Information 到42171，使用home参考网络');
  await page.locator('#send').click();
  check(requests.length===0,'Consent gate');
  await page.locator('#consent').check();
  await page.locator('#send').click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  const count=await page.locator('.stop-card').count();
  check(count>0&&count<=3,'At most three station cards');
  check((await page.locator('.message.assistant').last().innerText()).includes('聊天框'),'Free text fallback');
  for(const width of [1440,390,320]){
    await page.setViewportSize({width,height:900});
    check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Stop cards no overflow '+width);
    await page.screenshot({path:`output/playwright/station-choices-${width}.png`,fullPage:true});
  }
  await page.locator('.stop-card').first().click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check((await page.locator('.decision-view').first().innerText()).includes('Blk 109'),'Decision point appears without asking alternatives');
  check(await page.locator('.stop-card:enabled').count()===0,'Old station cards disabled');
  const branch=page.locator('.compact-route[data-service="61-D2"]').first();
  check((await branch.innerText()).includes('下车换乘'),'Transfer shown before expansion');
  const expansion=branch.getByRole('button',{name:'展开 61 路 的后续走法',exact:true}).first();
  const response=page.waitForResponse(r=>r.url().endsWith('/api/action'));
  await expansion.click();
  const payload=await (await response).json();
  check(payload.model_requests===0&&payload.usage.total_tokens===0,'Expand has no model cost');
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check((await branch.locator('.expand-panel').innerText()).includes('继续乘坐，无需下车'),'Continue on same vehicle shown');
  const clicks=requests.length;
  await expansion.click(); await expansion.click();
  check(requests.length===clicks,'Collapse and reopen use local panel');
  await branch.locator(':scope > .tree-next > .route-evidence > summary').click();
  const detail=branch.locator('.route-evidence .inline-action').first();
  await detail.click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check((await branch.innerText()).includes('上车延误'),'Original time components retained');
  for(const width of [1440,390,320]){
    await page.setViewportSize({width,height:900});
    check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Decisions no overflow '+width);
    await page.screenshot({path:`output/playwright/decision-branches-${width}.png`,fullPage:true});
  }
  check(errors.length===0,JSON.stringify(errors));
  check(requests.filter(r=>r.text).length===1,'Only initial text search sends chat request');
  await page.locator('#reset').click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check(await page.locator('.message').count()===0,'Reset clears controls and answers');
  return {passed:true,widths:[1440,390,320],realModelRequests:0,stationCards:count,requests:requests.length,pageErrors:errors};
}
