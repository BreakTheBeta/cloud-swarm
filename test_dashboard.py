# /// script
# requires-python = ">=3.12"
# dependencies = ["playwright"]
# ///
"""Run with uv run test_dashboard.py. No GPU or live service required."""
from pathlib import Path

def load(page):
    page.route('http://test.local/', lambda route: route.fulfill(
        content_type='text/html',body=Path('index.html').read_text().replace('__SLOT_K__','96')))
    page.route('**/swarm-mark.png',lambda route:route.fulfill(path='swarm-mark.png'))
    page.goto('http://test.local/')
    page.evaluate("""() => {
      busy=true; phase='Running'; started=Date.now();
      window.pushPost=id=>ingest({kind:'post',name:'agent-001',body:'Select this phrase '+id,id,t:id});
      pushPost(1);
      ingest({name:'agent-001',kind:'tool',command:'pwd',tool:'bash',t:1});
      ingest({name:'agent-001',kind:'result',output:'sample output',t:1});
      for(let k=0;k<25;k++)logChat(agents['agent-001'],{t:k},'Prompt','Hello '.repeat(20),'user');
      render();
    }""")
    page.wait_for_timeout(100)

def check(page):
    page.locator('#feed summary').first.click()
    page.evaluate("""() => {
      const text=document.querySelector('#feed .body').firstChild;
      getSelection().setBaseAndExtent(text,0,text,6);
      agents['agent-001'].log.scrollTop=20;
    }""")
    page.wait_for_timeout(80)
    result=page.evaluate("""() => {
      const original=document.querySelector('#feed details');
      let created=0;
      const observer=new MutationObserver(()=>{});
      observer.observe(feed,{childList:true,subtree:true});
      const t=performance.now();
      for(let j=2;j<=51;j++){pushPost(j); render()}
      const ms=performance.now()-t;
      for(const r of observer.takeRecords())created+=r.removedNodes.length;
      return {selected:getSelection().toString(),preserved:original.isConnected&&original.open,
              scroll:agents['agent-001'].log.scrollTop,removed:created,ms:Math.round(ms)};
    }""")
    print(result)
    assert result['selected']=='Select' and result['preserved'] and result['scroll']==20

def features(page):
    page.evaluate("""() => {
      run='fixture';
      ingest({kind:'post',name:'agent-002',id:52,reply:1,body:'X'.repeat(3000),t:51});
      ingest({kind:'idle',name:'agent-002',answer:'A'.repeat(2000),t:52});
      render();
    }""")
    page.locator('[data-tab="0"]').click()
    assert page.locator('.thread .entry').count()==1
    page.locator('.thread summary').click()
    page.evaluate("pushPost(53);render()")
    assert not page.locator('.thread').evaluate('e=>e.open')
    page.locator('.thread summary').click()
    page.locator('#size').click()
    assert page.locator('#feed.expanded').count()==1
    page.locator('#size').click()
    page.locator('.expand').first.click()
    assert page.locator('.lane.expanded').count()==1
    page.locator('.expand').first.click()
    assert page.locator('.lane.expanded').count()==0
    for width in (320,390,760,980,1440):
        page.set_viewport_size({'width':width,'height':800})
        assert page.evaluate("""() => [document.documentElement,feed,...all('.transcript')].every(e=>e.scrollWidth<=e.clientWidth+1)"""), width
    page.locator('[data-tab="2"]').click()
    assert page.locator('#feed article').count()==1
    page.locator('.fold').click()
    assert page.locator('.fold').get_attribute('aria-expanded')=='true'
    page.locator('.fold').click()
    page.locator('.respond').click()
    assert 'agent-002' in page.locator('#message').input_value()
    page.locator('[data-tab="3"]').click()
    assert page.locator('#feed details').first.evaluate('e=>e.open')
    page.evaluate("""() => {
      const e={kind:'delta',name:names[0],turn:100,index:0,text:'Streaming'};
      ingest(e);
      const node=agents[names[0]].block.node;
      getSelection().setBaseAndExtent(node,0,node,6);
      ingest({...e,text:' additional tokens'});
      paintLanes();
    }""")
    assert page.evaluate('getSelection().toString()')=='Stream'
    print('Thread, answer, chat selection, expansion and width checks passed')

def conversation(page):
    import json
    sent=[]
    def respond(route):
        sent.append(route.request.post_data_json['task'])
        route.fulfill(json={'id':'fixture'})
    def stream(route):
        offset=int(route.request.url.split('after=')[1])
        events=[]
        for i,body in enumerate(sent):
            events.extend([dict(kind='round' if i else 'user',body=body,t=0),
                           dict(kind='idle',name='agent-001',answer=str(36+i),t=1),
                           dict(kind='end',state='Finished',t=2)])
        data=dict(task='Test',phase='Finished',elapsed=2,events=events[offset:])
        route.fulfill(content_type='text/event-stream',body=f'id: {len(events)}\ndata: {json.dumps(data)}\n\n')
    page.route('**/runs/fixture/messages',respond)
    page.route('**/runs/fixture/stream*',stream)
    page.evaluate("reset();run='fixture';sessionStorage.setItem('swarm',run);busy=true;render()")
    for text in ('Multiply instead','Now add one'):
        page.locator('#message').fill(text)
        page.locator('#message').press('Control+Enter')
        page.wait_for_function("expected=>cursor===expected && ended && source.readyState===2",arg=3 if text=="Multiply instead" else 6)
        assert sent[-1]==text
    assert page.locator('#feed .answer').count()==2
    page.reload()
    page.wait_for_function("ended && source.readyState===2")
    assert page.locator('#feed .answer .body').all_text_contents()==['36','37']
    print('Steering, follow-up, stream resume and reload passed')

if __name__=='__main__':
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chrome')
        page=browser.new_page()
        page.set_default_timeout(3000)
        load(page)
        check(page)
        features(page)
        conversation(page)
        page.route('**/runs/example',lambda route:route.fulfill(path='example.json'))
        page.locator('#new').click()
        page.locator('#demo').click()
        page.wait_for_function("!!replay")
        page.locator('#go').click()
        page.wait_for_function("phase==='Sample complete'")
        page.locator('[data-tab="2"]').click()
        assert page.locator('#feed .answer').count()>=4
        assert page.locator('#composer').is_hidden()
        print('Recorded replay passed')
        browser.close()
