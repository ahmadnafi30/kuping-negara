# Bukti runtime LK-11

Pengujian dilakukan pada 29 November 2026 di Codespace LK-10 yang telah ada,
menggunakan Docker Linux, model MLflow yang sama, dan tiga replika instrumented.
Semua request uji memakai teks sintetis. Waktu berikut memakai WIB (UTC+7).

| Pengukuran | Baseline | Perubahan input sintetis |
| --- | --- | --- |
| Periode | 15:23:43-15:26:43 | 15:26:43-15:30:43 |
| Durasi | 180 detik | 240 detik |
| Concurrency / target RPS | 6 / 12 | 6 / 12 |
| Request berhasil / gagal | 2.160 / 0 | 2.880 / 0 |
| Hit masing-masing replika | 720, 720, 720 | 960, 960, 960 |
| RPS aktual generator | 12 | 12 |
| p95 sisi klien selama fase | 61,45 ms | 52,08 ms |
| p95 histogram HTTP server, snapshot akhir 1 menit | 45,58 ms | 25,00 ms |
| Mean confidence, snapshot akhir 1 menit | 55,41% | 46,49% |
| JSD rolling window per replika, snapshot akhir | 0,000015-0,000048 | 0,3643-0,3805 |
| CPU per replika, persen satu core | 7,53-7,75% | 7,10-7,48% |
| RAM per replika, cgroup container | 206,0-207,3 MiB | 205,9-207,6 MiB |
| Prometheus model targets | 3 UP | 3 UP |
| Alert perubahan distribusi | Tidak aktif | Firing pada tiga instance |

Total 5.040 request berhasil, masing-masing backend menerima 1.680 request.
Angka snapshot Prometheus memakai jendela satu menit dan resolusi scrape lima
detik; nilainya tidak sama dengan persentil seluruh fase di sisi klien.
Identitas image dan checksum model tercatat pada JSON pendamping. Dashboard
Grafana memiliki 15 panel dan health database `ok`. Pengujian kode gabungan
LK-10/LK-11: 48 tes lulus pada Windows dan Linux; konfigurasi Prometheus serta
lima aturan alert lulus `promtool`.

## Analisis monitoring dan model decay

Pada baseline, trafik tersebar merata dan komposisi prediksi mendekati referensi
sintetis: negatif 33,3%, netral 50%, positif 16,7%. Saat input diganti token
sintetis di luar contoh referensi, semua prediksi menjadi negatif. Confidence
rata-rata turun sekitar 8,9 poin persentase dan JSD melewati ambang 0,1. Aturan
menunggu setidaknya 100 baris dan satu menit sebelum firing. Bukti ini menunjukkan
dashboard dan aturan alert merespons perubahan pola prediksi yang disengaja.

Latensi, error, dan resource tetap normal pada kedua fase. Dengan demikian,
dashboard dapat membantu membedakan gangguan layanan dari perubahan sinyal model:
layanan yang sehat masih dapat menghasilkan pola prediksi yang perlu diperiksa.
Hasil ini mengukur perilaku pada beban 12 RPS, bukan kapasitas maksimum atau
bukti peningkatan throughput dibanding satu replika.

Perubahan distribusi keluaran belum membuktikan data drift pada populasi atau
model decay. Percakapan publik yang berubah secara wajar juga dapat mengubah
distribusi sentimen. Confidence bukan akurasi. Tindak lanjutnya adalah memeriksa
data input, memberi label acuan manusia pada sampel terbaru, dan membandingkan
Macro-F1 serta recall per kelas/program dengan baseline evaluasi representatif.
Model tetap berstatus simulasi dan `deployment_approved=false`; monitoring tidak
mengubah persetujuan deployment. Tidak ada pengukuran akurasi online tanpa label
acuan, dan tidak ada pengiriman notifikasi email/chat yang dikonfigurasi.

## Screenshot asli dari layanan berjalan

Trafik dan latensi saat fase perubahan input masih berjalan:

![Grafana operasional](grafana-operational.jpg)

CPU dan RAM pada tiap container:

![Grafana resource container](grafana-resources.jpg)

Perubahan confidence dan distribusi sentimen:

![Grafana confidence](grafana-confidence.jpg)

Kenaikan JSD terhadap referensi sintetis:

![Grafana drift](grafana-drift.jpg)

Ketiga endpoint model berhasil di-scrape:

![Prometheus targets](prometheus-targets.jpg)

Alert perubahan distribusi berstatus firing pada tiga instance:

![Prometheus alert firing](prometheus-alert-firing.jpg)

## Data pendamping

- `load-baseline.json` dan `load-shifted.json`: jumlah request, latensi klien,
  label prediksi, serta distribusi backend per fase.
- `verification-baseline.json` dan `verification-shifted.json`: container,
  image, scrape targets, metrik, alert, dan verifikasi dashboard.
- `production.json`, `image.json`, dan `baseline.json`: provenance model/image
  serta referensi sintetis. Artefak model dan kredensial tidak disertakan.

Screenshot diambil melalui browser dari Grafana/Prometheus yang berjalan,
bukan grafik yang direkonstruksi. Sesuai permintaan, laporan PDF tidak dibuat.
