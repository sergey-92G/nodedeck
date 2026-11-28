export function partitionCards(cards, mode) {
  if (!['port', 'protocol'].includes(mode)) return [{key: 'all', label: '', cards}];
  const buckets = new Map();
  for (const card of cards) {
    const port = Number(card.port);
    const key = mode === 'port'
      ? (Number.isInteger(port) && port > 0 && port <= 65535 ? port : null)
      : (String(card.protocol || '').trim().toUpperCase() || 'Не указан');
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(card);
  }
  return [...buckets.entries()].sort(([a], [b]) => mode === 'port'
    ? (a ?? Infinity) - (b ?? Infinity)
    : a.localeCompare(b, 'ru', {numeric: true}))
    .map(([key, items]) => ({key: String(key), label: mode === 'port'
      ? (key === null ? 'Без порта' : `Порт ${key}`) : key, cards: items}));
}
