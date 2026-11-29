import test from 'node:test';
import assert from 'node:assert/strict';
import {scanProgress} from '../ui-prototype/src/scanProgress.js';
test('scan stages, elapsed UTC time and incomplete progress are honest',()=>{
 const job={status:'running',progress_phase:'identify',progress_current:100,progress_total:100,found_count:3,started_at:'2026-11-12T00:00:00'};
 const view=scanProgress(job,new Date('2026-11-12T00:01:05Z'));
 assert.equal(view.percent,99);
 assert.match(view.detail,/Найдено: 3/);
 assert.match(view.detail,/1 мин 5 с/);
 assert.equal(view.label,'Распознавание приложений');
 assert.equal(scanProgress({...job,progress_phase:'enrich'}).percentLabel,'…');
 assert.equal(scanProgress({...job,status:'completed'}).percent,100);
 assert.equal(scanProgress(null).percentLabel,'—');
});
test('staged progress exposes fractional movement',()=>{
 const job={status:'running',progress_phase:'popular',progress_current:512,progress_total:10000};
 assert.equal(scanProgress(job).percentLabel,'5,1%');
 assert.equal(scanProgress(job).label,'Проверка популярных портов');
 assert.equal(scanProgress({...job,progress_phase:'discovery'}).label,'Поиск активных устройств');
});
