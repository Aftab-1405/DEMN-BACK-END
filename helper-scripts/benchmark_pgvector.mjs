// Disposable PostgreSQL integration checks. Reads only SQL compiled by the companion script.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { PGlite } from '@electric-sql/pglite'
import { vector } from '@electric-sql/pglite-pgvector'

const q = JSON.parse(readFileSync(0, 'utf8'))
const migration = name => readFileSync(new URL('../migrations/' + name + '.sql', import.meta.url), 'utf8')
const pg = new PGlite({extensions: {vector}})
const rows = async sql => (await pg.query(sql)).rows
const ready = async () => Object.values((await rows(q.probe))[0])[0]
const report = {cases: []}

async function compare(size) {
  const test = {size, python_read_ms: [], native_rank_ms: []}
  for (const table of ['posts','reels']) {
    const offset = table === 'posts' ? 0 : 1
    await pg.exec(`TRUNCATE ${table};
      INSERT INTO ${table} (id, user_id, embedding, created_at)
      SELECT i, 1, array_to_json(ARRAY[1.0, (2*i+${offset}+100)/1000.0] ||
        array_fill(0.0::numeric, ARRAY[766]))::text, timestamp '2025-01-01' + i * interval '1 minute'
      FROM generate_series(1,${size / 2}) i;
      ANALYZE ${table};`)
  }
  for (let i=0; i<=q.runs; i++) {
    const start = performance.now()
    test.groups = [await rows(q.python[0]), await rows(q.python[1])]
    const middle = performance.now()
    test.ranked = await rows(q.native)
    const end = performance.now()
    if (i) {
      test.python_read_ms.push(+(middle-start).toFixed(3))
      test.native_rank_ms.push(+(end-middle).toFixed(3))
    }
    assert.equal(test.ranked[0].total, size)
    assert.equal(test.ranked.length, Math.min(20,size))
  }
  report.cases.push(test)
}

try {
  await pg.exec(`
    CREATE TABLE posts(id integer primary key, user_id integer, created_at timestamp,
      embedding text, verification_status text default 'flagged');
    CREATE TABLE reels (LIKE posts INCLUDING ALL);
    CREATE TABLE fact_checks (id integer primary key, post_id integer, reel_id integer,
      created_at timestamp, status text);
    INSERT INTO posts VALUES (1,1,now(),'bad'), (2,1,now(),'[1,2]'), (3,1,now(),null),
      (4,1,now(),array_to_json(array_fill(0,ARRAY[768]))::text),
      (5,1,now(),array_to_json(ARRAY[1] || array_fill(0,ARRAY[767]))::text);
  `)
  assert.equal(await ready(),false)
  await pg.exec(migration('add_search_vectors'))
  await pg.exec(migration('add_search_vectors'))
  assert.equal(await ready(),true)
  report.engine=(await rows("SELECT version(), extversion FROM pg_extension WHERE extname='vector'"))[0]
  assert.deepEqual((await rows(q.native)).map(r=>r.id),[5])
  await pg.exec("UPDATE posts SET embedding = NULL WHERE id=5")
  assert.equal((await rows(q.native)).length,0)
  for (const n of [10,100,1000]) await compare(n)
  await pg.exec(`
    INSERT INTO posts VALUES (501,1,now(),'[0,1]'),
      (502,2,now(),array_to_json(ARRAY[1] || array_fill(0,ARRAY[767]))::text);
    UPDATE posts SET embedding=array_to_json(ARRAY[1] || array_fill(0,ARRAY[767]))::text,
      created_at=timestamp '2020-01-01' WHERE id=501;
    INSERT INTO fact_checks VALUES (1,501,NULL,now(),'flagged'),(2,501,NULL,now(),'verified'),
      (3,NULL,1,now(),'FLAGGED');
  `)
  assert.equal((await rows(q.python[0])).some(r=>r.id===501),false)
  const winner=(await rows(q.posts))[0]
  assert.equal(winner.id,501)
  assert.equal(winner.total,501)
  assert.equal((await rows(q.native))[0].id,501)
  assert.deepEqual((await rows(q.filtered)).map(r=>[r.kind,r.id]),[['reel',1]])
  await pg.exec(migration('remove_search_vectors'))
  assert.equal(await ready(),false)
  assert.equal((await rows("SELECT count(embedding) AS n FROM posts"))[0].n,502)
  report.checks = 'Migration, repeat migration, invalid vectors, updates, author isolation, latest status, single type, best match beyond cap and rollback passed'
  process.stdout.write(JSON.stringify(report))
} catch (err) {
  console.error(err.message, err.stack?.slice(0,400))
  process.exitCode=1
} finally {
  await pg.close()
}
