const phases = {pressure:"Пауза: высокая загрузка таблицы соединений",pending:'В очереди',ping:'Подготовка адресов',discovery:'Поиск активных устройств',popular:'Проверка популярных портов',remaining:'Проверка остальных портов',no_hosts:'Активные устройства не обнаружены',waiting:'Ожидание сканера Nmap',ports:'Проверка TCP-портов',identify:'Распознавание приложений',enrich:'Обновление описаний и значков',interrupted:'Проход не завершён',done:'Проход завершён'};
export function scanProgress(job, now=new Date()) {
 if(!job)return {percent:0,percentLabel:'—',label:'Готово к запуску',detail:'Новые веб-приложения появятся автоматически.'};
 const active=['pending','running'].includes(job.status);
 const percent=job.status==='completed'?100:Math.max(0,Math.min(active?99:100,Math.floor(1000*(job.progress_current||0)/(job.progress_total||1))/10));
 const date=value=>new Date(value&& !/(Z|[+-]\d\d:\d\d)$/.test(value)?value+'Z':value);
 const seconds=Math.max(0,Math.floor(((job.finished_at?date(job.finished_at):now)-date(job.started_at||job.created_at))/1000))||0;
 const label=phases[job.status==='pending'?'pending':job.progress_phase]||'Подготовка сканирования';
 return {elapsed:`${Math.floor(seconds/60)} мин ${seconds%60} с`,percent,percentLabel:job.progress_phase==='enrich'&&active?'…':percent===0&&job.progress_current>0?'<1%':`${percent.toLocaleString("ru-RU",{maximumFractionDigits:1})}%`,label,
  detail:`${label} · Найдено: ${job.found_count||0} · Прошло: ${Math.floor(seconds/60)} мин ${seconds%60} с${active?' · Результаты сохраняются по мере обнаружения':''}`};
}

export function currentScanJob(jobs, now=new Date()) {
 const active=jobs.find(job=>['pending','running'].includes(job.status));
 if(active)return active;
 const job=jobs[0];
 if(job?.status!=='cancelled'||!job.finished_at)return job;
 const value=job.finished_at;
 const finished=Date.parse(/(Z|[+-]\d\d:\d\d)$/.test(value)?value:value+'Z');
 return Number.isFinite(finished)&&now-finished>=30*60*1000?null:job;
}
