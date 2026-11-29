import {api} from './api';

// A job survives closing the view. Never mistake a later operator's job for ours.
export async function maintenanceJob(path, body) {
  const started = await api(path, 'POST', body);
  const deadline = Date.now() + 315000;
  while (Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 1200));
    const job = await api(path + '/status?job_id=' + encodeURIComponent(started.job_id));
    if (job.job_id !== started.job_id) throw new Error('Операция завершена или сервер перезапущен. Обновите данные.');
    if (job.state === 'completed') return job.result;
    if (job.state !== 'running') throw new Error(job.error || 'Операция прервана.');
  }
  throw new Error('Ожидание завершено. Проверьте результат операции после обновления страницы.');
}
