# Taskspace di PaaS tim

Panduan untuk [CLI dan control plane tim](../paas/README.md) pada commit `b39a887`. Langkah berikut untuk demo HTTP di jaringan tepercaya. Image diuji dengan Docker lokal. Deployment ke cluster dan pull anonim dari registry perlu diuji sesudah publikasi.

## 1. Pilih registry dan login

Jalankan dari root `cloud-computing-fp` pada runner atau mesin build. Gunakan shell yang sama sampai selesai. Pastikan perubahan di `saas/` sudah di-commit dan working tree untuk folder tersebut bersih. Jangan build di container host. PaaS hanya bisa menarik **image publik**.

**Docker Hub** — buat repository publik `taskspace`. Gunakan nama akun huruf kecil dan masukkan access token dengan izin tulis saat login. Lihat [panduan push Docker Hub](https://docs.docker.com/docker-hub/repos/manage/hub-images/push/).

```sh
DOCKER_USER=namaakun
docker login -u "$DOCKER_USER"
REPO="$DOCKER_USER/taskspace"
```

**GHCR** — gunakan username GitHub dan personal access token (classic) dengan scope `write:packages` sebagai password. Untuk akun organisasi gunakan namespace organisasi huruf kecil di REPO. Setelah push pertama, buka GitHub → Packages → taskspace → Package settings → Change visibility → Public. Paket baru default private. Lihat [panduan Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).

```sh
GH_USER=namaakun
docker login ghcr.io -u "$GH_USER"
REPO="ghcr.io/$GH_USER/taskspace"
```

## 2. Build dan push

Satu repository menampung dua tag berbeda. `$SHA` untuk web, `migrate-$SHA` hanya untuk migrasi sementara jika runner tidak memiliki koneksi ke jaringan database. Keduanya memakai migrasi dari commit yang sama. Jangan mengirim file .env, token atau URL database sebagai argumen build.

```sh
set -eu
git ls-files --error-unmatch saas/Dockerfile saas/prisma/schema.prisma >/dev/null
test -z "$(git status --porcelain -- saas)"
SHA=$(git rev-parse HEAD)
IMAGE="$REPO:$SHA"
MIGRATION="$REPO:migrate-$SHA"
docker build --build-arg DEPLOYMENT_ID="$SHA" -t "$IMAGE" ./saas
docker build --target migrate -t "$MIGRATION" ./saas
docker push "$IMAGE"
docker push "$MIGRATION"
```

Pakai arsitektur host cluster. Bila build dari ARM untuk host x86-64, tambahkan `--platform linux/amd64` pada kedua build. Sesudah mengatur visibilitas, coba pull tanpa login memakai direktori konfigurasi Docker kosong. Hentikan jika pull gagal.

```sh
ANON=$(mktemp -d)
docker --config "$ANON" pull "$IMAGE"
docker --config "$ANON" pull "$MIGRATION"
```

## 3. Buat database dan terapkan skema

Gunakan URL control plane dari tim. Instal CLI di virtualenv Python 3.9+ di luar repo. Pastikan nama aplikasi, database dan aplikasi migrasi belum digunakan layanan lain. Periksa `paas list`. Gunakan nama dan secret terpisah untuk setiap lingkungan.

```sh
python3 -m venv "$HOME/.venvs/taskspace-paas"
. "$HOME/.venvs/taskspace-paas/bin/activate"
python3 -m pip install ./paas/cli
paas login --url "${PAAS_URL:?Isi PAAS_URL dari tim PaaS}"
paas list
APP=taskspace
DB=taskspace-db
JOB=taskspace-migrate
paas db create "$DB" --version 17
```

CLI menyediakan PostgreSQL internal tenant. `paas db attach DB APP` mengisi `DATABASE_URL` dan memicu rolling update. Jangan menyalin URL localhost dari .env. Jangan tampilkan `paas db info` atau `paas env` tanpa argumen pada rekaman demo karena output dapat berisi secret.

Pilih **satu** cara migrasi. Jalankan hanya satu proses migrasi per database pada satu waktu.

- **Runner dengan akses privat** — setelah `npm ci` di saas, jalankan `npm run db:deploy` dengan `DATABASE_URL` tujuan dari secret store. Target Docker migrate boleh dilewati sepenuhnya.
- **Runner di luar tenant** — CLI belum menyediakan job sekali jalan. Deploy target migrate sebagai aplikasi sementara satu replika menggunakan perintah berikut. Pastikan `$JOB` khusus untuk migrasi ini. Aplikasi ini hanya melayani status, tanpa endpoint untuk mengeksekusi perintah atau mengubah data lewat HTTP.

```sh
paas deploy "$JOB" "$MIGRATION" --port 3000 --replicas 1 \
  --memory 512 --cpus 0.5 --health-path /health
paas db attach "$DB" "$JOB"
JOB_URL=$(paas info "$JOB" --json | python3 -c 'import sys,json; print(json.load(sys.stdin)["url"])')
test "$(curl -fsS "$JOB_URL/health")" = migrated
paas delete "$JOB" --yes
```

Sebelum attach, `/health` mengembalikan `waiting`. Replika pengganti menjalankan `prisma migrate deploy` dan baru mendengarkan HTTP jika sukses. Setelah `migrated`, hapus **hanya aplikasi sementara** agar PaaS tidak menjalankannya lagi. Jangan panggil `paas db delete`. Jika gagal, hentikan rollout dan periksa `paas logs "$JOB"` serta status database sebelum mengulang. Replika web tidak menjalankan migrasi.

## 4. Deploy awal dan demo tiga replika

Siapkan dua secret acak independen, misalnya masing-masing dari `openssl rand -hex 32`. Simpan di secret store dan ekspor sebagai JWT_SECRET dan METERING_API_TOKEN di runner. Jangan gunakan tracing shell. CLI menerima nilai environment lewat argumen proses sehingga gunakan runner tepercaya. Gunakan akun, token dan data sementara untuk demo HTTP.

Deploy satu replika dengan liveness agar router mengalokasikan URL kampus. Selama bootstrap, jangan gunakan halaman aplikasi sampai origin, secret dan database terpasang. Jalankan blok ini hanya untuk aplikasi baru.

```sh
: "${JWT_SECRET:?Isi JWT_SECRET}" "${METERING_API_TOKEN:?Isi METERING_API_TOKEN}"
paas deploy "$APP" "$IMAGE" --port 3000 --replicas 1 \
  --memory 512 --cpus 0.5 --health-path /api/health
ORIGIN=$(paas info "$APP" --json | python3 -c 'import sys,json; print(json.load(sys.stdin)["url"])')
paas db attach "$DB" "$APP"
paas deploy "$APP" "$IMAGE" --health-path '/api/health?ready=1' \
  --env "APP_ORIGIN=$ORIGIN" --env ALLOW_INSECURE_HTTP=true \
  --env "JWT_SECRET=$JWT_SECRET" --env "METERING_API_TOKEN=$METERING_API_TOKEN"
node saas/scripts/smoke.mjs "$ORIGIN"
paas scale "$APP" 3
paas info "$APP"
node saas/scripts/smoke.mjs "$ORIGIN"
```

Buka `$ORIGIN/register`. Gunakan persis skema, hostname dan port yang terdaftar. Jika memakai alias, sesuaikan APP_ORIGIN tanpa slash akhir. Aplikasi memakai Origin untuk CSRF dan audience JWT. Untuk HTTPS gunakan origin HTTPS dan ALLOW_INSECURE_HTTP=false. Cookie tidak terisolasi per port, gunakan hostname tepercaya yang berbeda per lingkungan.

`/api/health` memeriksa proses. `/api/health?ready=1` mengembalikan 503 bila konfigurasi atau skema database bermasalah. Periksa bahwa `paas info` menampilkan tiga replika berjalan dan database yang benar. Gunakan dua profil browser untuk menguji isolasi workspace dan refresh sesi. Pastikan kuota menyisakan ruang untuk router, database, replika pengganti dan host cadangan. Pool default maksimal 3 koneksi per proses, hingga 12 untuk tiga replika ditambah satu pengganti.

## 5. Rilis berikutnya dan pemulihan

Pertahankan tag lama. Build dari SHA baru, terapkan migrasi yang kompatibel dengan kedua versi, kemudian jalankan dari root repo dengan IMAGE baru. CLI mempertahankan attachment, environment dan jumlah replika saat opsi tersebut tidak diberikan.

```sh
paas deploy "$APP" "$IMAGE" --health-path '/api/health?ready=1'
paas info "$APP"
node saas/scripts/smoke.mjs "$ORIGIN"
```

Jika rilis baru bermasalah, cek `paas logs "$APP"`, jalankan `paas rollback "$APP"` bila ada previous image, lalu ulangi smoke test. Rollback mengganti image saja. Pertahankan kolom lama, kontrak API, key JWT dan aset statis versi sebelumnya selama transisi. Uji perpindahan halaman saat dua SHA hidup bersamaan di staging.

**Batas platform saat ini** — PostgreSQL dikelola oleh PaaS tanpa volume atau backup. Jika host database hilang, control plane dapat membuat database kosong dan mengganti DATABASE_URL. Migrasi hanya membuat skema. Akun, task dan counter perlu dipulihkan dari backup terpisah. Sepakati volume persisten, backup, retensi dan uji restore dengan tim PaaS sebelum memakai data penting. Tiga replika web tetap bergantung pada satu database.
