// Injected BEFORE the page's own script by test_page_smoke.js: records every JavaScript error and fakes the backend,
// so the real, unmodified page code runs end to end.
window.__errs = [];
window.addEventListener('error', function(e){ window.__errs.push('error: ' + e.message); });
window.addEventListener('unhandledrejection', function(e){ window.__errs.push('rejection: ' + (e.reason && e.reason.message || e.reason)); });
(function(){
  var tables = ['features','raw_channel_affinity','raw_touch_log','recommendations','recommendations_final','ref_partd_benchmark','uplift_train','v_recommendations'];
  var cols = ['hcp_id','specialty','region','state','practice_setting','years_in_practice','pct_medicare','pct_commercial','pct_medicaid','mean_patient_age','pct_cvd_comorbid','glucoren_reject_rate','segment','growth_group','decile'];
  var runPolls = 0;
  function opt(t,l,w,e){ return {title:t,layer:l,what:w,expect:e}; }
  function perf(decision){ var win=function(a,b,pred,real,ratio,breach,status){ return {window_start:a,window_end:b,weeks:[a,b],n_rows:2400,selected_contacts:720,n_treated:180,n_control:180,predicted_uplift:pred,realized_uplift:real,realized_ci95:real==null?null:[real-0.2,real+0.2],ratio:ratio,threshold_uplift:pred==null?null:pred/2,status:status||'eligible',breach:breach,reason:'r'}; };
    return {decision:decision,reason:decision+' reason.',cutoff:'2026-06-01',latest_outcome_week:'2026-06-29',threshold:{breach_ratio:0.5,required_consecutive_windows:2,window_weeks:2,min_window_rows:500},
      windows:[win('2026-06-08','2026-06-15',1.0345,0.1441,0.1393,true),win('2026-06-22','2026-06-29',1.0412,0.5671,0.5447,false),win('2026-07-06','2026-07-13',null,null,null,null,'insufficient')],
      partial_weeks:['2026-07-20'],consecutive_breaches:0,triggered_by:[],caveat:'Estimate for a simplified policy: it does not reproduce every Layer 2 rule or load a serialized champion.',
      simulated:window.__sim?{scenario:'degraded',label:'Degraded',note:'SIMULATED evidence note.'}:null,error:null,evidence_id:'abc'}; }
  var routes = {
    '/api/state': function(){ window.__stateCalls=(window.__stateCalls||0)+1; if(window.__stateFail) return {__status:500,error:'Job exceeded rate limits'}; return {state:{layer1_model_version:'v2-thru-2026-06-29',model_cutoff:'2026-06-29',latest_outcome_week:'2026-06-29',new_outcome_weeks:window.__newWeeks||0,outcome_weeks_total:26},
        published:{model_version:'v2-thru-2026-06-29',contacts:1800,call:807,email:262,digital:731,substituted:725,compliance_failures:0,withheld:0,hcps:6000},
        demo:window.__demo?{changes:[{option:'consent',hcp_id:'H104623'}]}:{changes:[]},busy:window.__busy||null,rules:{window_weeks:2,min_window_rows:500,breach_ratio:0.5,required_windows:2},operator:window.__operator!==false,active_run:window.__active||null,recs:window.__recsPending?{status:'pending',published_at:'2026-11-14 23:46:16',source_changed_at:'2026-11-15 21:26:52'}:{status:'current',published_at:'2026-11-14 23:46:16',source_changed_at:'2026-11-14 23:00:00'}}; },
    '/api/options': function(){ if(window.__optsFail) return {__status:500,error:'Job exceeded rate limits'}; var o={};
        o.consent=Object.assign(opt('I. Option','Layer 2','what','expect'),{candidates:[{hcp_id:'H100001',priority_rank:1,segment:'Movers'},{hcp_id:'H100002',priority_rank:2,segment:'Core'}]});
        o.rewind=Object.assign(opt('II. Option','Layer 1','what','expect'),{choices:[{weeks_back:1,model_cutoff:'2026-06-22',new_outcome_weeks:1,full_windows:0},{weeks_back:4,model_cutoff:'2026-06-01',new_outcome_weeks:4,full_windows:2}]});
        o.simulate=Object.assign(opt('III. Option','Layer 1','what','expect'),{choices:[{scenario:'degraded',label:'Degraded'},{scenario:'healthy',label:'Healthy'}]}); return o; },
    '/api/datasets': function(){ return tables.map(function(t,i){ return {table_id:t,row_count:i*1000,last_modified:'2026-11-14 23:46:00'}; }); },
    '/api/table': function(u){ var n=decodeURIComponent((u.split('name=')[1]||'')); var restricted=['run_log','demo_changes'].indexOf(n)>=0;
        return {table:n,columns:restricted?['run_ts','agent','step']:cols,rows:[1,2,3,4,5].map(function(i){ return (restricted?['run_ts','agent','step']:cols).map(function(c){ return c+'_'+i; }); }),restricted:restricted,note:restricted?'Sensitive columns are hidden for this table.':null}; },
    '/api/inject': function(u,o){ var b=JSON.parse(o.body); window.__injected=(window.__injected||[]); window.__injected.push(b); return {task:b.option==='consent'?'t1':b.option==='simulate'?'t3':'t2'}; },
    '/api/task/t1': function(){ window.__t1polls=(window.__t1polls||0)+1; if(window.__t1polls===1) return {id:'t1',status:'running',step:'Recomputing Layer 2',summary:null}; return {id:'t1',status:'done',summary:{option:'consent',hcp_id:'H100001',email_consent_before:1,seconds:12.3,
        summary:'Email consent withdrawn for H100001. Layer 1 (model) unchanged: 0 of 6,000 HCPs differ.',
        layer1:{model_version:'v2-thru-2026-06-29',model_channel:'email',hcps_changed:0,total:6000},
        layer2:{hcps_changed:5,total:6000,before:'email',after:'call',reason:'email blocked: no email consent -> substituted call',examples:[]}}}; },
    '/api/task/t2': function(){ return {id:'t2',status:'done',summary:{option:'rewind',summary:'Layer 1 was retrained only through 2026-06-01.'}}; },
    '/api/task/t3': function(){ return {id:'t3',status:'done',summary:{option:'simulate',scenario:'degraded',summary:'Simulated model performance is on: Degraded.'}}; },
    '/api/week': function(u){ window.__weekCalls=(window.__weekCalls||[]); window.__weekCalls.push(u);
        if(window.__weekFail) return {__status:500,error:'warehouse unavailable'};
        var q={}; (u.split('?')[1]||'').split('&').forEach(function(p){ var kv=p.split('='); if(kv[0]) q[kv[0]]=decodeURIComponent((kv[1]||'').replace(/\+/g,' ')); });
        var actFor=function(id){ if(id==='H100002') return null; if(id==='H100003') return {weeks:[],months:[]};
          return {weeks:[{week:'2026-05-11',action:'none',responded:false},{week:'2026-05-18',action:'email',responded:true},{week:'2026-05-25',action:'call',responded:true},{week:'2026-06-01',action:'call',responded:true},
                         {week:'2026-06-08',action:'none',responded:false},{week:'2026-06-15',action:'email',responded:false},{week:'2026-06-22',action:'none',responded:false},{week:'2026-06-29',action:'none',responded:false}],
                  months:[{month:'2026-06',rep_calls:4,samples:11,emails_sent:1,emails_opened:0,site_visits:4},{month:'2026-05',rep_calls:0,samples:0,emails_sent:7,emails_opened:3,site_visits:7},{month:'2026-04',rep_calls:1,samples:3,emails_sent:4,emails_opened:2,site_visits:9}]}; };
        var by={call:'Rep',email:'Marketing Cloud',digital:'Agency'};
        var all=[['H100001',1,'call','Movers','Midwest','Rep 1 (Midwest)',true],['H100002',2,'digital','Core','West','Rep 5 (West)',false],['H100003',3,'email','Long tail','South','Rep 3 (South)',false],
                 ['H100004',4,'call','Movers','Midwest','Rep 1 (Midwest)',false],['H100005',5,'call','Core','Northeast','Rep 2 (Northeast)',false]].map(function(a){ return {hcp_id:a[0],rank:a[1],channel:a[2],by:by[a[2]],segment:a[3],region:a[4],rep:a[5],
            short:a[3]+'; 3 wk since last call; opens 43% of emails',why:'Reason for '+a[0]+'. In the last 4 weeks: 1 call, 1 email and 0 digital touches.',message:'Suggested message for '+a[0]+'.',pmid:'123',study:'A comparator study',done:a[6],activity:actFor(a[0])}; });
        var f=all.filter(function(r){ return (!q.channel||q.channel==='all'||r.channel===q.channel) && (!q.rep||q.rep==='all'||r.rep===q.rep); });
        var off=+q.offset||0, lim=Math.min(+q.limit||25,3);
        return {rows:f.slice(off,off+lim),total:f.length,offset:off,limit:lim,progress:{done:window.__doneCount==null?2:window.__doneCount,target:100},
                reps:['Rep 1 (Midwest)','Rep 2 (Northeast)','Rep 3 (South)','Rep 4 (Southeast)','Rep 5 (West)'],scoring_week:'2026-06-29',model_version:'v2',data_as_of:window.__noAsof?null:{sources:[{source:'Your recent contacts (calls, emails, digital)',period:'Last 4 weeks, up to Jun 29, 2026',refresh:'Updated weekly'},{source:'Email opens and website visits',period:'Last 12 months, Jul 2025 to Jun 2026',refresh:'Updated monthly'},{source:'Prescription results',period:'For contacts up to Jun 29, 2026',refresh:'Updated weekly, arrive after contacts'},{source:'Priority order',period:'Based on results up to Jun 29, 2026',refresh:'Retrained when measured performance drops'}],line:'one-line version'}}; },
    '/api/done': function(u,o){ if(window.__doneFail) return {__status:500,error:'could not save'}; var b=JSON.parse(o.body); window.__doneLog=(window.__doneLog||[]); window.__doneLog.push(b); return {hcp_id:b.hcp_id,done:b.done,scoring_week:'2026-06-29'}; },
    '/api/preview': function(){ var p=perf(window.__decision||'HOLD'); return {state:{},performance:p,gate1:{decision:p.decision,reason:p.reason,performance:p},gate2:{decision:'SKIP',reason:'No differences.'}}; },
    '/api/ask': function(){ return {answer:'The top **HCP** is H1.\n\n| Region | Call |\n| :--- | :--- |\n| West | 133 |\n\n* one\n* two',tools_used:[{tool:'ask_data'}],sql:'SELECT region, COUNT(*) FROM nba_chat.recommendations GROUP BY region',sql_rows:5}; },
    '/api/run': function(){ if(window.__runBlocked) return {__status:409,error:'a workflow run is paused at a gate (continue or abort it first)'}; runPolls=0; return {run_id:window.__runId||'r1'}; },
    '/api/run/r3': function(){ return {id:'r3',mode:'auto',status:'running',error:null,elapsed:5,steps:[{id:'refresh',title:'Refresh features',status:'running',reason:'',facts:{},narration:null,seconds:null}],waiting:null,before:null,after:null,verify:null,report:null}; },
    '/api/run/r4': function(){ return {id:'r4',mode:'stepper',status:'waiting',error:null,elapsed:9,steps:[{id:'freshness',title:'Freshness check',status:'done',reason:'Hold.',facts:{},narration:null,seconds:4}],waiting:{key:'gate1',prompt:'Gate 1 decided: HOLD. Nothing new. Continue to the Layer 2 check?',options:['continue','abort']},before:null,after:null,verify:null,report:null}; },
    '/api/run/r2': function(){ return {id:'r2',mode:'stepper',status:'waiting',error:null,elapsed:3,steps:[{id:'layer2_gate',title:'Layer 2 gate',status:'done',reason:'Nothing would change.',facts:{},narration:null,seconds:1}],
        waiting:{key:'gate2',prompt:'Layer 2 will be SKIPPED. Nothing would change. Continue to skip it.',options:['continue','abort']},before:null,after:null,verify:null,report:null}; },
    '/api/run/r2/control': function(){ window.__controls=(window.__controls||0)+1; return {ok:true}; },
    '/api/run/r1': function(){ runPolls++; return {id:'r1',mode:'auto',status:'done',waiting:null,error:null,elapsed:12.3,
        steps:[{id:'refresh',title:'Refresh features',status:'done',reason:'Rebuilt.',facts:{},narration:'It refreshed.',seconds:4.1},
               {id:'layer1_eval',title:'Layer 1: evaluate the current model on the unseen outcomes',status:'done',reason:'HOLD reason.',facts:perf(window.__decision||'HOLD'),narration:null,seconds:5.5},
               {id:'layer2_gate',title:'Layer 2 gate',status:'done',reason:'Differs.',facts:{examples:[{hcp_id:'H1',before:'call',after:'digital',why:'cap'}],decision:'RUN'},narration:null,seconds:6.2}],
        before:{model_version:'v',contacts:1,call:1,email:0,digital:0,substituted:0,compliance_failures:0},after:{model_version:'v',contacts:1,call:1,email:0,digital:0,substituted:0,compliance_failures:0},
        verify:{status:'PASS',checks:[{name:'check',ok:true,detail:'fine'}]},report:'- all good'}; }
  };
  var plans={},marks={},reopenedDays={};
  function sampleRows(rep){
    var path='/api/week?rep='+encodeURIComponent(rep||'all');
    return routes['/api/week'](path).rows.concat(routes['/api/week'](path+'&offset=3').rows);
  }
  routes['/api/call-plan']=function(u){
    if(window.__weekFail)return {__status:500,error:'warehouse unavailable'};
    var rep=new URL(u,'http://localhost').searchParams.get('rep');
    var base=routes['/api/week']('/api/week');
    return {demo_day:base.scoring_week,target:rep==='all'?500:100,reps:base.reps,dates:base.data_as_of,rows:sampleRows(rep).concat(sampleRows(rep).map(function(r){return Object.assign({},r,{archived:true})})).map(function(r){
      return {hcp_id:r.hcp_id,week:r.archived?'2026-06-22':'2026-06-29',is_current:!r.archived,blocked_reason:r.rank===1?'email blocked: no email consent':null,final_channel:r.channel,priority_rank:r.rank,rep:r.rep,
        specialty:r.rank%2?'Cardiology':'Primary care',substituted_from:r.rank===1?'email':null,
        reopened_day:r.archived?null:reopenedDays[r.hcp_id],completed:r.archived?(r.hcp_id==='H100004'?'2026-06-24':null):r.hcp_id in marks?marks[r.hcp_id]:r.done?base.scoring_week:null,planned:!r.archived&&plans[r.hcp_id]||null,
        brief:r.rank===1?'No email consent on file.':'Last call: 3 weeks ago.',why_now:r.why,message_guidance:r.message,evidence_title:r.study,evidence_pmid:r.pmid};
    })};
  };
  routes['/api/contact-activity']=function(u){var id=new URL(u,'http://localhost').searchParams.get('hcp');
    return {activity:sampleRows('all').find(function(r){return r.hcp_id===id}).activity}};
  routes['/api/plan']=function(u,o){var b=JSON.parse(o.body);plans[b.hcp_id]=b.planned;return {planned:b.planned}};
  var saveDone=routes['/api/done'];
  routes['/api/done']=function(u,o){var result=saveDone(u,o),b=JSON.parse(o.body);if(!result.__status){
      var row=routes['/api/call-plan']('/api/call-plan?rep=all').rows.find(function(r){return r.is_current&&r.hcp_id===b.hcp_id});
      reopenedDays[b.hcp_id]=b.done?null:(row.completed||row.reopened_day);marks[b.hcp_id]=b.done?b.call_date:null;
    }return result};
  window.fetch = function(u, o){
    var path = String(u).split('?')[0]; var fn = routes[path];
    var body = fn ? fn(String(u), o) : {error:'no route '+path}; var st = fn ? (body.__status||200) : 404;
    return Promise.resolve({status:st, ok:st<300, json:function(){ return Promise.resolve(body); }});
  };
})();
