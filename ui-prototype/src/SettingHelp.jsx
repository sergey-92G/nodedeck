import React,{useEffect,useId,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {CircleHelp,X} from 'lucide-react';

const descriptions={
 discovery_nmap_mode:'Nmap распознаёт только новые IP:порт. Известные сервисы проверяются через TCP; временная недоступность не вызывает повторное распознавание. Изменение версии на прежнем порту проверяется ручным сканированием. В ручном режиме новые порты обнаруживаются без Nmap.',
 discovery_tcp_rate:'Общий предел TCP-подключений в секунду при фоновом обнаружении. Меньшее значение снижает нагрузку, но увеличивает длительность обхода.',
 discovery_nmap_retry_sec:'Пауза перед повторной попыткой Nmap, если новый порт обнаружен, но распознать его не удалось.',
 arp_scan_enabled:'Разрешает ARP-сканирование локальной сети для обнаружения IP- и MAC-адресов устройств.',
 health_check_enabled:'Включает периодическую проверку доступности сохранённых сервисов.',
 health_check_interval:'Время между проверками доступности сервисов, в секундах.',
 stale_remove_days:'Срок недоступности сервиса перед удалением. Значение 0 отключает автоматическое удаление.',
 arp_interval:'Интервал фонового ARP-обнаружения, в секундах.',
 arp_probe_new_hosts:'Проверять сервисы у новых адресов, обнаруженных через ARP.',
 arp_probe_delay:'Пауза между проверками новых ARP-адресов, в секундах.',
 arp_probe_max_hosts:'Ограничение количества новых ARP-адресов, проверяемых за проход.',
 arp_iface:'Сетевой интерфейс для ARP-обнаружения. Пустое значение оставляет автоматический выбор.',
 arp_extra_hosts:'Дополнительные IP-адреса для обнаружения. Разделяйте адреса запятыми.',
 health_offline_after_failures:'Количество неудачных проверок, после которого сервис считается недоступным.',
 discovery_schedule:'Время запуска в UTC (например, 03:00) или интервал в часах (например, 6h). Используется режимом «По расписанию».',
 scan_cidr_default:'Подсети для обнаружения устройств в формате CIDR, например 192.168.1.0/24.',
 host_scan_ports:'TCP-порты для обнаружения устройств, перечисленные через запятую.',
 custom_css:'Дополнительные CSS-правила для оформления интерфейса.',
};
export function settingHelp(key,schema){
 const actual=schema.anyOf?.find(x=>x.type!=='null')||schema;
 const parts=[descriptions[key]||schema.description||actual.description||({boolean:'Включает или отключает этот параметр.',integer:'Введите целое число.',number:'Введите числовое значение.',string:'Укажите значение этого параметра.'}[actual.type]||'Настройка сохраняется кнопкой «Сохранить».')];
 if(actual.minimum!==undefined)parts.push(`Минимум: ${actual.minimum}.`);
 if(actual.maximum!==undefined)parts.push(`Максимум: ${actual.maximum}.`);
 if(actual.maxLength!==undefined)parts.push(`Не более ${actual.maxLength} символов.`);
 if(actual.enum)parts.push(`Допустимые значения: ${actual.enum.join(', ')}.`);
 if(schema.default!==undefined&&schema.default!==null&&!/token|password|secret/i.test(key))parts.push(`По умолчанию: ${typeof schema.default==='boolean'?(schema.default?'включено':'выключено'):JSON.stringify(schema.default)}.`);
 return parts.join(' ');
}
function HelpDialog({label,help,onClose}){
 const ref=useRef(null),id=useId();
 useEffect(()=>{ref.current.showModal()},[]);
 return createPortal(<dialog ref={ref} className="editor-dialog setting-help-dialog" aria-labelledby={id} onCancel={onClose} onClick={e=>{e.stopPropagation();if(e.target===e.currentTarget)onClose()}}><div className="dialog-content"><div className="section-heading"><h2 id={id}>{label}</h2><button type="button" className="icon-button" aria-label="Закрыть справку" onClick={onClose}><X size={18}/></button></div><p>{help}</p></div></dialog>,document.body);
}
export function SettingCaption({label,help}){
 const [open,setOpen]=useState(false);
 return <span className="setting-caption"><span>{label}</span><button type="button" className="setting-help-button" aria-label={`Справка: ${label}`} title={`Справка: ${label}`} onClick={e=>{e.preventDefault();e.stopPropagation();setOpen(true)}}><CircleHelp size={15}/></button>{open&&<HelpDialog label={label} help={help} onClose={()=>setOpen(false)}/>}</span>;
}
