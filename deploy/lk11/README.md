# LK-11 - Observabilitas Kuping Negara

Monitoring otomatis untuk model MLflow LK-10: tiga replika model, Nginx,
Prometheus, dan Grafana. Endpoint native `POST /invocations` tetap menghasilkan
`{"predictions": [...]}`. Setiap replika menyediakan `GET /metrics`.

Lihat [hasil uji, screenshot, dan analisis monitoring](evidence/README.md).

## Persiapan dan menjalankan

Siapkan LK-10 terlebih dahulu mengikuti `../lk10/README.md`: ekspor model
Production yang diverifikasi dan image `kuping-negara-serving:lk10` beserta
receipt `.artifacts/image.json`. Registry hanya diperlukan saat menyiapkan
ekspor LK-10, bukan setiap kali menjalankan monitoring.

Windows, dari root repositori:

```powershell
cd deploy/lk11
..\lk10\.venv\Scripts\python.exe manage.py prepare
..\lk10\.venv\Scripts\python.exe manage.py up
```

Linux/Codespaces, dari `deploy/lk11`, dengan environment Python LK-10 aktif:

```bash
python manage.py prepare
python manage.py up
```

Untuk Codespace baru, pilih konfigurasi **Kuping Negara - LK-11 monitoring**
di `.devcontainer/lk11/devcontainer.json`. Konfigurasi memasang dependensi dan
menyiapkan forwarding tiga port monitoring. Artefak model dan receipt LK-10
tetap perlu disiapkan atau dipindahkan sesuai panduan LK-10; konfigurasi tidak
melatih model baru maupun mengambil model dari Docker laptop secara otomatis.

`prepare` memeriksa checksum model, membuat baseline sintetis dari model yang
sama, dan membuat password Grafana acak di `.env` lokal. Jangan commit `.env`,
artefak model, maupun data pengguna. `up` memverifikasi receipt image LK-10,
membangun image turunan, lalu menyalakan tiga replika dan monitoring. Satu worker
per container diperlukan agar registry metrik per replika konsisten.

| Layanan | Alamat lokal |
| --- | --- |
| Gateway prediksi | http://localhost:8003/invocations |
| Prometheus targets | http://localhost:9090/targets |
| Prometheus alerts | http://localhost:9090/alerts |
| Grafana | http://localhost:3000 |
| Dashboard | http://localhost:3000/d/kuping-negara-lk11 |

Login Grafana memakai user `admin` dan password pada `.env`. Sumber data dan
dashboard otomatis diprovision dari folder `grafana/`. Port host berbeda dari
LK-09/LK-10. Di Codespaces gunakan port forwarding privat atau tunnel:

```bash
gh codespace ports forward 3000:3000 9090:9090 8003:8003 -c NAMA_CODESPACE
```

## Simulasi beban dan verifikasi

```bash
python manage.py load --phase baseline --duration 180 --concurrency 6 --rps 12
python manage.py verify
python manage.py load --phase shifted --duration 180 --concurrency 6 --rps 12
python manage.py verify
```

Di Windows gunakan interpreter LK-10 seperti perintah persiapan. Hasil JSON
disimpan di `.evidence/`. Load generator membatasi laju target; throughput aktual
bisa lebih rendah jika model lambat. Setiap hasil menyertakan jumlah request,
kegagalan, p95 sisi klien, dan hit per backend. Verifikasi menuntut tiga container
healthy dengan image identik, tiga target model UP, metrik prediksi dan resource
pada setiap replika, serta nol kegagalan instrumentasi.

Fase baseline mengulang 12 contoh sintetis; fase shifted memakai token di luar
contoh baseline untuk mendemonstrasikan perubahan confidence dan distribusi
prediksi. Ini simulasi perubahan input, bukan bukti drift pada data X sebenarnya.
Biarkan trafik berjalan saat mengambil screenshot agar panel menampilkan grafik
aktif. Simpan bukti dashboard operasional, dashboard kualitas, Prometheus targets,
dan alert di `evidence/` untuk laporan. Bukti runtime terpilih ada pada folder itu
setelah pengujian; `.evidence/` adalah output kerja yang tidak dilacak Git.

## Metrik dan panel

| Metrik | Pengertian |
| --- | --- |
| `kn_inference_requests_total{status}` | Request HTTP inferensi, termasuk request gagal; tidak termasuk healthcheck/scrape |
| `kn_inference_http_duration_seconds` | Waktu server penuh, termasuk parsing dan monitoring probabilitas |
| `kn_model_predict_duration_seconds` | Durasi `MLflow predict`, sebelum penghitungan tambahan untuk monitoring |
| `kn_predictions_total{sentiment,program}` | Jumlah baris teks, berbeda dari jumlah request jika memakai batch |
| `kn_prediction_confidence` | Histogram probabilitas kelas tertinggi |
| `kn_class_probability{sentiment}` | Histogram probabilitas untuk masing-masing kelas |
| `kn_prediction_js_divergence` | JSD distribusi label 1000 baris terakhir per replika terhadap baseline sintetis |
| `kn_prediction_window_rows` | Ukuran sampel rolling window; alert drift perlu setidaknya 100 baris |
| `kn_resource_cpu_seconds_total{scope}` | CPU kumulatif; rate x 100 = persen satu core |
| `kn_resource_memory_bytes{scope}` | RAM cgroup v2 container; fallback berlabel `process` |
| `kn_monitoring_failures_total` | Kegagalan pengukuran probabilitas; prediksi tetap dikembalikan |
| `kn_model_info` | Identitas versi model, checksum, status simulasi dan approval |

Prometheus memakai DNS discovery tipe A ke `api-service`, setiap 5 detik, dan
scrape langsung masing-masing IP replika. Scraping tidak melewati load balancer.
CPU/RAM dibaca dari cgroup v2 masing-masing container; cAdvisor tidak diperlukan
untuk metrik ini. `verify` meminta scope container agar bukti RAM/CPU tidak
tercampur dengan fallback process pada pengujian lokal.

Label program dibatasi ke `mbg`, `ckg`, `kopdes`, `sekolah_rakyat`, dan `other`.
Raw text, user ID, dan URL tidak digunakan sebagai label Prometheus.

## Alert dan analisis model decay

Aturan di `alerts.yml` mencakup replika kurang dari tiga, p95 di atas 500 ms,
server error lebih dari 5%, JSD di atas 0,1 selama satu menit dengan setidaknya
100 baris, dan kegagalan instrumentasi. Ambang ini adalah nilai awal demonstrasi,
bukan klaim SLO LK-01 yang sudah disetujui. Alert terlihat di Prometheus dan panel
Grafana; pengiriman email/chat tidak dikonfigurasi.

Penurunan confidence, perubahan distribusi sentimen, dan kenaikan JSD memicu
review input serta sampling anotasi. Pergeseran topik percakapan yang wajar juga
bisa mengubah distribusi; confidence tinggi tidak menjamin prediksi benar.
Model decay dikonfirmasi dengan sampel terbaru yang diberi label acuan manusia,
kemudian dibandingkan Macro-F1 dan recall per kelas/program dengan baseline
evaluasi yang representatif. Target proposal Macro-F1 0,75 tidak boleh dipakai
sebagai metrik runtime tanpa label acuan.

Model yang digunakan tetap model LK-07/LK-10 untuk simulasi pembelajaran,
`deployment_approved=false`. Menambahkan monitoring tidak mempromosikan model,
mengubah artefak, maupun mengklaim kesiapan produksi.

## Pemeriksaan dan penghentian

```bash
python -m pip install -r ../lk10/requirements-tools.txt -r requirements-monitoring.txt pytest httpx
python -m pytest tests -q
docker compose config --quiet
docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
docker compose exec -T prometheus promtool check rules /etc/prometheus/alerts.yml
docker compose ps
docker compose logs --tail 80 api-service prometheus grafana
docker compose stop
```

Untuk membuat ulang dashboard setelah mengubah generator:
`python generate_dashboard.py`. Volume Prometheus dan Grafana bertahan setelah
`docker compose down`; jangan menambahkan `-v` jika histori masih diperlukan.

Dependensi tambahan image diisolasi dalam `requirements-monitoring.in`.
Untuk meregenerasi manifest dari root repositori:

```bash
uv pip compile --python-version 3.12 deploy/lk11/requirements-monitoring.in --output-file deploy/lk11/requirements-monitoring.txt
```

## Referensi

- [MLflow local serving](https://mlflow.org/docs/latest/ml/deployment/deploy-model-locally/)
- [Prometheus configuration and DNS discovery](https://prometheus.io/docs/prometheus/latest/configuration/)
- [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/)
- [Prometheus histograms](https://prometheus.io/docs/practices/histograms/)
