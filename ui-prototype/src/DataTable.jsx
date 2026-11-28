import React, {Fragment, useState} from 'react';
import {flexRender, getCoreRowModel, getSortedRowModel, getExpandedRowModel, useReactTable} from '@tanstack/react-table';
import {ChevronRight} from 'lucide-react';
import './data-table.css';

export function DataTable({data, columns, label, renderDetails, empty='Нет записей'}) {
 const [sorting,setSorting]=useState([]);
 const [expanded,setExpanded]=useState({});
 const table=useReactTable({data,columns,state:{sorting,expanded},onSortingChange:setSorting,onExpandedChange:setExpanded,
  getRowId:row=>String(row.id),getCoreRowModel:getCoreRowModel(),getSortedRowModel:getSortedRowModel(),
  getExpandedRowModel:getExpandedRowModel(),getRowCanExpand:()=>Boolean(renderDetails),autoResetExpanded:false});
 if(!data.length)return <p className="table-empty">{empty}</p>;
 return <div className="data-table-scroll"><table className="data-table" aria-label={label}><thead>{table.getHeaderGroups().map(group=><tr key={group.id}>
  {renderDetails&&<th aria-label="Подробности"/>}{group.headers.map(header=><th key={header.id} aria-sort={header.column.getIsSorted()==='asc'?'ascending':header.column.getIsSorted()==='desc'?'descending':'none'}>
   {header.column.getCanSort()?<button onClick={header.column.getToggleSortingHandler()}>{flexRender(header.column.columnDef.header,header.getContext())}<span aria-hidden="true">{header.column.getIsSorted()==='asc'?' ↑':header.column.getIsSorted()==='desc'?' ↓':' ↕'}</span></button>:flexRender(header.column.columnDef.header,header.getContext())}
  </th>)}</tr>)}</thead><tbody>{table.getRowModel().rows.map(row=><Fragment key={row.id}><tr>
   {renderDetails&&<td><button className="table-expand" aria-label={`Результаты задания ${row.id}`} aria-expanded={row.getIsExpanded()} onClick={row.getToggleExpandedHandler()}><ChevronRight size={16}/></button></td>}
   {row.getVisibleCells().map(cell=><td key={cell.id}>{flexRender(cell.column.columnDef.cell,cell.getContext())}</td>)}
  </tr>{row.getIsExpanded()&&<tr className="table-details"><td colSpan={columns.length+1}>{renderDetails(row.original)}</td></tr>}</Fragment>)}</tbody></table></div>;
}
