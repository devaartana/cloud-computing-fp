# Taskspace

Todo SaaS untuk Part 2 vdc-cluster. Satu proses Next.js App Router melayani UI dan Route Handlers. Semua replika memakai PostgreSQL eksternal yang sama per lingkungan. Setiap registrasi membuat satu workspace privat dengan satu akun. UI memakai bahasa Inggris, Geist lokal, Tailwind, komponen shadcn/ui yang disesuaikan di `src/components/ui` dan Lucide. Tema awal terang.

**[Panduan push Docker Hub atau GHCR dan deploy ke PaaS](DEPLOY.md)** mencakup PostgreSQL, migrasi, demo tiga replika dan rollback.

**Pipeline:** setiap push ke `main` yang mengubah `saas/` menjalankan [`saas-app.yml`](../.github/workflows/saas-app.yml): lint dan unit test, build dan push `ghcr.io/<owner>/saas:<sha>`, deploy `saas-staging` yang baru (app dan database) dan smoke test, lalu staging dihapus lagi, lalu deploy ke `saas` (rolling update) dengan rollback otomatis bila smoke test gagal. Langkah deploy-nya adalah [`deploy.sh`](deploy.sh), yang juga bisa dijalankan manual: `saas/deploy.sh APP DATABASE IMAGE MIGRATION_IMAGE`.

## Menjalankan secara lokal

Jalankan semua perintah dari direktori `saas/` di repositori tim.

Gunakan Node 24 seperti pada image produksi, npm, PostgreSQL 17 dan OpenSSL. Untuk pengembangan lokal, Node 20.19+ dan 22.12+ juga didukung. Argon2id memakai `@node-rs/argon2`. Jalankan `npm ci` pada sistem tujuan dengan dependensi opsional aktif agar modul native yang sesuai ikut terpasang. Bila sudah punya database dev kosong, lewati langkah Docker database dan isi sendiri `DATABASE_URL`.

Contoh berikut menggunakan shell POSIX, membuat database lokal di volume Docker dan membuat file `.env` baru. Jalankan sekali di checkout baru. Simpan `.env` selama volume dipakai agar password tetap sama.

```sh
npm ci
(
  set -eu
  umask 077
  test ! -e .env
  export POSTGRES_PASSWORD="$(openssl rand -hex 32)"
  docker network create taskspace-dev
  docker run -d --name taskspace-db --network taskspace-dev \
    -p 127.0.0.1:5432:5432 -e POSTGRES_PASSWORD \
    -e POSTGRES_USER=taskspace -e POSTGRES_DB=taskspace \
    -v taskspace-data:/var/lib/postgresql/data postgres:17-alpine
  sed -e "s/REPLACE_ME/$POSTGRES_PASSWORD/" \
      -e "s/^JWT_SECRET=.*/JWT_SECRET=$(openssl rand -hex 32)/" \
      -e "s/^METERING_API_TOKEN=.*/METERING_API_TOKEN=$(openssl rand -hex 32)/" \
      .env.example > .env
  until docker exec taskspace-db pg_isready -U taskspace -h localhost; do sleep 1; done
)
npm run db:generate
npm run db:deploy
npm run dev
```

Buka [registrasi](http://localhost:3000/register). Pakai host, skema dan port persis seperti `APP_ORIGIN`. Jika port berubah, sesuaikan juga origin dan gunakan `PORT=3100 npm run dev`. Jalankan kembali database lokal yang sudah dihentikan dengan `docker start taskspace-db`.

## Build dan uji image lokal

Hentikan dev server yang menggunakan port 3000. Pakai database dari langkah sebelumnya. Perintah berikut menyesuaikan URL database hanya di environment proses Docker. Jangan menyalin file secret ke dalam image.

```sh
docker build -t taskspace:local --build-arg DEPLOYMENT_ID=local .
(
  set -a
  . ./.env
  set +a
  export DATABASE_URL="$(printf '%s' "$DATABASE_URL" | sed 's/@localhost:/@taskspace-db:/')"
  docker run -d --name taskspace-web --network taskspace-dev \
    --memory=512m --memory-swap=512m --cpus=0.5 \
    -p "127.0.0.1:$PORT:$PORT" --env-file .env -e DATABASE_URL taskspace:local
)
npm run smoke -- http://localhost:3000
docker logs taskspace-web
```

Hanya source file yang dibutuhkan build yang masuk konteks Docker. Image menjalankan `node server.js` sebagai user non-root, menyertakan output standalone, Prisma Client dan aset statis. Tidak ada migrasi di startup. Host produksi hanya menarik image dari registry. Jangan menjalankan build di container host.

## Kualitas dan pengujian

```sh
npm run lint
npm run typecheck
npm test
npm run build
```

Jalankan pengujian integrasi terhadap instance **khusus pengujian**. Skrip membuat akun acak dan menulis data persisten. Jangan arahkan ke produksi. Siapkan database kosong terpisah memakai langkah di atas. Ekspor token dari lingkungan uji yang sama.

```sh
(
  set -a
  . ./.env
  set +a
  export TEST_URL="$APP_ORIGIN"
  npm run test:integration
  CLIENTS=4 SECONDS_TO_RUN=20 node scripts/load.mjs
)
```

Untuk dua replika, jalankan container kedua dengan nama dan port luar berbeda (misalnya `127.0.0.1:3001:3000`). Pertahankan nilai `APP_ORIGIN`, database dan semua secret. Ekspor `TEST_REPLICA_URL=http://localhost:3001` sebelum menjalankan tes. Untuk tiga replika, tambahkan `TEST_THIRD_URL=http://localhost:3002`. Tes mendistribusikan request paralel dengan cookie yang sama ke semua URL tersebut. `APP_ORIGIN` tetap URL publik. Tanpa URL kedua, suite memakai satu instance.

Migrasi awal ada di `prisma/migrations`. Untuk perubahan skema, gunakan `npx prisma migrate dev --name nama_perubahan` hanya pada database pengembangan dengan hak membuat shadow database. Tinjau SQL, regenerasi client dan commit skema serta migrasinya bersama. Gunakan `npm run db:deploy` dari runner untuk menerapkan migrasi yang tersimpan.

## Konfigurasi

Lihat [contoh environment](.env.example). Jangan pakai nilai dari demo di produksi.

| Nama | Ketentuan |
| --- | --- |
| DATABASE_URL | URL PostgreSQL. Encode karakter khusus dalam kredensial. Gunakan TLS dengan verifikasi sertifikat untuk jaringan tidak tepercaya. |
| JWT_SECRET, METERING_API_TOKEN | Dua nilai acak independen minimal 32 karakter, misalnya masing-masing dari `openssl rand -hex 32`. Samakan antarreplika dan pisahkan antarlingkungan. |
| APP_ORIGIN | Origin eksternal kanonis tanpa slash akhir, termasuk port nonstandar. Menentukan validasi CSRF dan audience JWT. |
| ALLOW_INSECURE_HTTP | Default false untuk HTTPS. Set true hanya pada lingkungan HTTP demo yang terisolasi. Kombinasi skema yang salah menggagalkan readiness. |
| NODE_ENV | Image menggunakan production. Biarkan Next mengatur nilainya di dev dan build. |
| PORT, HOSTNAME | Default image 3000 dan `0.0.0.0`. Pastikan runtime tidak mengganti bind address dengan nama container. |
| DB_POOL_MAX | Maksimum koneksi per proses, default 3, rentang 1–20. |
| DEPLOYMENT_ID | Argumen build opsional. Di runner isi dengan commit SHA yang sama dengan tag image untuk identifikasi versi Next. |
