// English uses the displayed copy as most translation keys. Store those
// strings once in the bundle, while keeping the authored JSON and the runtime
// resource dictionary unchanged (including explicit translations).
module.exports = function compactLocaleLoader(source) {
  this.cacheable?.();
  const identities = [];
  const groups = new Map();
  for (const [key, value] of Object.entries(JSON.parse(source))) {
    if (key === value) {
      identities.push(key);
      continue;
    }
    const split = key.lastIndexOf(".");
    const prefix = split < 0 ? "" : `${key.slice(0, split + 1)}`;
    const suffix = split < 0 ? key : key.slice(split + 1);
    if (!groups.has(prefix)) groups.set(prefix, []);
    groups.get(prefix).push([suffix, value]);
  }
  return `module.exports = Object.fromEntries([
    ...${JSON.stringify(identities)}.map(key => [key, key]),
    ...${JSON.stringify([...groups])}.flatMap(([prefix, rows]) => rows.map(([key, value]) => [prefix + key, value]))
  ]);`;
};
