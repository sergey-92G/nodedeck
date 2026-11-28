// A prefixed ID is exact; plain text also retains address and name matching.
export function matchesRecordSearch(id, text, query) {
 const term = query.trim().toLowerCase();
 const exact = term.match(/^[#№]\s*(\d+)$/);
 if (exact) return String(id) === exact[1].replace(/^0+(?=\d)/, '');
 return String(id) === term || text.toLowerCase().includes(term);
}
