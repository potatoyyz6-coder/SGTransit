// Browser-only fixtures: intercept model calls; never send an actual chat or use a key.
// Run with playwright-cli run-code against python -m agent.web --port 8768.
async (page) => {
  const check=(ok,label)=>{if(!ok)throw new Error(label);};
  const errors=[], requests=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/api/config',route=>route.fulfill({json:{csrf:'browser-fixture',model:'browser-fixture',configured:true}}));
  await page.route('**/api/reset',route=>route.fulfill({json:{ok:true}}));
  await page.route('**/api/chat',async route=>{
    requests.push(route.request().postDataJSON());
    if(requests.length===3)return route.fulfill({status:503,json:{error:'合成失败，请稍后重试。'}});
    await route.fulfill({json:{ok:true,text:requests.length===1
      ? '浏览器合成测试数据，不是实时路线。\n16189 → 42171\n乘车 20 + 等待 15 + 缓冲 3 + 上车延误 3 分钟。\n接驳未知。<script>window.injected=true</script>'
      : '合成备选：继续乘坐不新增等待；换车需要新的等待。只能采用已有完整原始路线。',
      seconds:1,model_requests:3,tool_calls:2,usage:{total_tokens:100},
      trace:[{tool:'transit_plan',ok:true,milliseconds:5},{tool:'transit_route_detail',ok:true,milliseconds:1}]}});
  });
  await page.goto('http://127.0.0.1:8768/');
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check(requests.length===0,'No automatic paid request');
  await page.locator('[data-example]').first().click();
  check((await page.locator('#message').inputValue()).includes('Signature'),'Example fills input');
  await page.locator('#send').click();
  check((await page.locator('#error').innerText()).includes('勾选'),'Consent gate');
  check(requests.length===0,'No request without consent');
  await page.locator('#consent').check();
  await page.locator('#send').click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check(await page.locator('.message.assistant').count()===1,'Answer rendered');
  check(await page.evaluate(()=>window.injected===undefined),'No HTML execution');
  await page.locator('summary').click();
  check(await page.locator('details li').count()===2,'Tool trace visible');
  await page.locator('#message').fill('还有备选吗？');
  await page.locator('#send').click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check(await page.locator('.message.assistant').count()===2,'Follow-up retained');
  check(requests.every(r=>r.consent===true),'Consent on requests');
  for(const width of [1440,390,320]){
    await page.setViewportSize({width,height:900});
    check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'No overflow '+width);
    await page.screenshot({path:`output/playwright/chat-fixture-${width}.png`,fullPage:true});
  }
  await page.locator('#message').fill('失败测试');
  await page.locator('#send').click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check((await page.locator('#error').innerText()).includes('合成失败'),'HTTP failure visible');
  await page.locator('#reset').click();
  await page.waitForFunction(()=>!document.getElementById('send').disabled);
  check(await page.locator('.message').count()===0,'Reset clears messages');
  check(errors.length===0,JSON.stringify(errors));
  await page.unroute('**/api/config');
  await page.unroute('**/api/chat');
  await page.unroute('**/api/reset');
  await page.reload();
  return {passed:true,widths:[1440,390,320],mockedChatRequests:requests.length,realModelRequests:0,pageErrors:errors};
}
