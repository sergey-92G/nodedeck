import {AppTextarea} from './FormFields';
import React from 'react';
import {ScanPortSelector,scanPortParams} from './ScanPortSelector';
export function QuickScan({config,network,value,onChange,disabled,onSubmit}){
 const cidr=value.cidr??config.scan_cidr_default??network?.local_network??'';
 return <form autoComplete="off" id="quick-scan" className="quick-scan" onSubmit={e=>{e.preventDefault();onSubmit({cidr,...scanPortParams(value,config)})}}>
  <fieldset disabled={disabled}><legend className="sr-only">Быстрые настройки</legend><div className="quick-scan-fields">
   <label className="config-field">IP-адреса и диапазоны<AppTextarea required rows={2} maxLength={4096} placeholder="192.168.1.0/24, 192.168.2.10-192.168.2.30" value={cidr} onChange={e=>onChange({...value,cidr:e.target.value})}/></label>
   <ScanPortSelector config={config} value={value} onChange={onChange}/>
  </div><small>Для этого запуска. Адреса и диапазоны — через запятую.</small></fieldset>
 </form>
}
