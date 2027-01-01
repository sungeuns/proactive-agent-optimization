"use strict";
// STORE already-compressed gzip members, one ASCII name per entry. Fixed
// timestamps and no extra attributes or paths from the source spreadsheet.
const AisleZip = (() => {
  const encode = (s) => new TextEncoder().encode(s);
  const lookup = Array.from({ length: 256 }, (_, n) => {
    for (let j = 0; j < 8; j++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
    return n >>> 0;
  });
  function crc(bytes) {
    let value = 0xffffffff;
    for (const b of bytes) value = lookup[(value ^ b) & 255] ^ (value >>> 8);
    return (value ^ 0xffffffff) >>> 0;
  }
  function header(size, pairs) {
    const raw = new Uint8Array(size),
      v = new DataView(raw.buffer);
    for (const [offset, value, bits = 16] of pairs) v["setUint" + bits](offset, value, true);
    return raw;
  }
  function archive(entries) {
    const local = [],
      directory = [];
    let offset = 0,
      length = 0;
    for (const e of entries) {
      const name = encode(e.name),
        b = e.bytes;
      const common = [
        [0, 20],
        [8, 33],
        [10, crc(b), 32],
        [14, b.length, 32],
        [18, b.length, 32],
        [22, name.length],
      ];
      const at = (n) => common.map(([i, ...rest]) => [i + n, ...rest]);
      local.push(header(30, [[0, 0x04034b50, 32], ...at(4)]), name, b);
      directory.push(header(46, [[0, 0x02014b50, 32], [4, 20], ...at(6), [42, offset, 32]]), name);
      offset += 30 + name.length + b.length;
      length += 46 + name.length;
    }
    const end = header(22, [
      [0, 0x06054b50, 32],
      [8, entries.length],
      [10, entries.length],
      [12, length, 32],
      [16, offset, 32],
    ]);
    return new Blob([...local, ...directory, end], { type: "application/zip" });
  }
  async function gzip(text) {
    const stream = new Blob([text]).stream().pipeThrough(new CompressionStream("gzip"));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }
  async function pack(text, live) {
    const { prices, ...spec } = Aisle.read(text);
    const catalog = { name: "catalog.json", bytes: encode(JSON.stringify({ v: 1, ...spec })) };
    const list = Aisle.blocks(text),
      groups = [];
    for (let i = 0; i < list.length; i += 8) {
      if (!live()) return null;
      const chunk = await Promise.all(
        list
          .slice(i, i + 8)
          .map(async ({ name, text, count }) => ({ name, count, bytes: await gzip(text) })),
      );
      groups.push(...chunk);
    }
    if (!live()) return null;
    const whole =
      spec.parts === 1
        ? groups[0].bytes
        : await gzip(
            Aisle.blocks(Aisle.create({ ...spec, parts: 1, prices, approved: true }))[0].text,
          );
    return {
      groups,
      archive: archive([catalog, ...groups]),
      whole: whole.length,
      catalog: catalog.bytes.length,
    };
  }
  function frontier(text, current) {
    return archive([
      { name: "notice.json", bytes: encode(text) },
      { name: "current.json", bytes: encode(JSON.stringify(current)) },
    ]);
  }
  return Object.freeze({ pack, frontier });
})();
