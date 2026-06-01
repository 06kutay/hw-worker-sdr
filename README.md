# 📡 hw-worker-sdr: LTE SDR Hardware Worker Microservice

Bu mikroservis, pasif LTE spektrum tarama ve SIB çözümleme (`srsue`) donanım katmanını gRPC API servis arayüzü ile paketleyen ve **`lte-sib-parser`** ile doğrudan entegre olan donanım worker servisidir. 

Proje mimarisi gereğince, her SDR aygıtı (LimeSDR Mini 2.0 veya USRP B205) kendine özel bir konteyner örneği (instance) olarak çalışır. Yüksek frekans bandı (>= 1.5 GHz) ve düşük frekans bandı (< 1.5 GHz) taramaları, paralel olarak iki ayrı worker konteyneri tarafından yönetilir.

---

## 🏗️ Servis Mimarisi ve Akış Diyagramı

Worker ilk ayağa kalktığında donanımı kontrol eder ve ardından kendini ana Backend'e kaydeder (Service Discovery).

```mermaid
sequenceDiagram
    participant Device as LimeSDR / USRP Hardware
    participant DM as Device Manager
    participant ZMQ as ZMQ Publisher (PUB)
    participant gRPC as gRPC Server
    participant Backend as Main Backend (Control)

    DM->>Device: Probe (LimeUtil / uhd_find_devices)
    alt Donanım Çevrimdışı (Offline)
        DM->>ZMQ: sdr_{serial}_health (device_offline)
        gRPC-->>Backend: GetHealth() -> NOT_SERVING
    else Donanım Çevrimiçi (Online)
        DM->>ZMQ: sdr_{serial}_health (ready)
        DM->>Backend: RegisterMicroservice(Control & Data Endpoints)
        gRPC-->>Backend: GetHealth() -> SERVING
    end
    
    rect rgb(240, 240, 240)
        Note over Backend, gRPC: Tarama Kampanyası Başlatma
        Backend->>gRPC: StartScan(earfcns, gain, timeouts)
        gRPC->>ZMQ: Event: tuning
        gRPC->>Device: srsue (Direct Subprocess)
        Device-->>ZMQ: Event: decoded (MIB / SIB1 / SIB5)
        Device-->>gRPC: SQLite DB Update
        Backend->>gRPC: GetScanResults(scan_id)
        gRPC-->>Backend: CellInfo & NeighborRelation list
    end
```

---

## 📂 Repo Yapısı

```
hw-worker-sdr/
├── proto/
│   ├── sdr_worker.proto          # gRPC servis ve mesaj tanımları
│   ├── sdr_worker_pb2.py         # Derlenmiş gRPC mesaj sınıfları
│   └── sdr_worker_pb2_grpc.py    # Derlenmiş gRPC servis stubs
├── src/
│   ├── main.py                   # Mikroservis entry point ve Registration
│   ├── grpc_server.py            # gRPC API implementasyonu
│   ├── zmq_publisher.py          # ZMQ PUB ile real-time progress yayını
│   ├── device_manager.py         # SDR donanım kontrolü ve reconnect döngüsü
│   ├── sib_scanner.py            # srsue subprocess yönetimi ve stdout parse
│   ├── earfcn_validator.py       # 3GPP TS 36.101 standardı doğrulama
│   ├── result_parser.py          # SQLite veritabanı okuma (sqlite3)
│   ├── neighbor_analyzer.py      # SIB4/5/6/7 komşu ve yön analizörü
│   └── config.py                 # Pydantic BaseSettings config
├── tests/
│   └── test_microservice.py      # pytest test paketi
├── Dockerfile                    # Çoklu sürücü (UHD + LimeSuite) Docker imajı
├── requirements.txt              # Bağımlılık listesi
├── .env.example                  # Çevre değişkenleri şablonu
└── README.md                     # Kurulum ve test dokümantasyonu
```

---

## ⚙️ Çevre Değişkenleri (.env)

| Değişken | Açıklama | Varsayılan |
| :--- | :--- | :--- |
| `GRPC_PORT` | gRPC servisinin dinleyeceği port | `50051` |
| `ZMQ_PUB_PORT` | ZMQ real-time olay yayınlama portu | `5556` |
| `BACKEND_GRPC_ADDR` | Main Backend'in kontrol RPC adresi | `localhost:50050` |
| `SDR_TYPE` | Donanım modeli (`limesdr` veya `usrp`) | `limesdr` |
| `SDR_SERIAL` | Cihazın USB seri numarası | `""` |
| `SDR_ROLE` | Taramadan sorumlu olduğu band rolü (`high` / `low`) | `high` |
| `SDR_ANTENNA` | Anten portu seçimi (Boş bırakılırsa rolüne göre otomatik seçilir) | `""` |
| `FREQ_THRESHOLD_MHZ`| Yüksek/Düşük band ayrım frekansı (MHz) | `1500` |
| `DEFAULT_GAIN` | SDR RX kazancı (dB) | `40` |
| `DEFAULT_TIMEOUT` | Kanal başına tarama süresi (sn) | `20` |
| `DEFAULT_EXTRA_TIMEOUT`| Çözülen SIB başına kazanılan ek süre (sn) | `10` |
| `DEVICE_PATH` | SDR udev symlink düğümü | `/dev/sdr_device_1` |
| `MOCK_SDR` | Donanımsız test ortamları için simülatör modu | `false` |

---

## 🛠️ Kurulum ve Çalıştırma

### 1. Yerel Virtual Environment ile Başlatma

Öncelikle proto dosyalarını derlemek ve servisleri ayağa kaldırmak için:

```bash
# 1. Sanal ortam oluşturun ve paketleri kurun
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 2. Proto dosyalarını Python modüllerine derleyin
python3 -m grpc_tools.protoc -I. --python_out=. --grpc_python_out=. proto/sdr_worker.proto

# 3. Servisi başlatın (Donanım yoksa .env dosyasında MOCK_SDR=true yapın)
PYTHONPATH=. python3 src/main.py
```

### 2. Docker Konteyner Derleme ve Çalıştırma

```bash
# Docker imajını derleyin (Build sırasında srsRAN derlenecektir)
docker build -t hw-worker-sdr:latest .

# Yüksek Band SDR 1 Örneği Çalıştırma:
docker run -d \
  --name sdr_worker_high \
  --network host \
  --device /dev/sdr_device_ high:/dev/sdr_device_1 \
  -e GRPC_PORT=50051 \
  -e ZMQ_PUB_PORT=5556 \
  -e SDR_TYPE=limesdr \
  -e SDR_SERIAL=1DBB4CC5EE717D \
  -e SDR_ROLE=high \
  --restart unless-stopped \
  hw-worker-sdr:latest
```

---

## 🧪 Entegrasyon Testleri ve API Kullanımı

### 1. gRPC API Testi (`grpcurl`)

Mikroservisin sunduğu tüm metodları ve reflection özelliğini `grpcurl` ile test edebilirsiniz.

```bash
# Servis şemasını listeleme
grpcurl -plaintext localhost:50051 list

# Health Status alma
grpcurl -plaintext localhost:50051 sdr_worker.SDRWorkerService/GetHealth

# EARFCN Validation Testi (Band 3 ve Band 20 kanalları için)
grpcurl -plaintext -d '{"earfcns": [1300, 6300]}' localhost:50051 sdr_worker.SDRWorkerService/ValidateEarfcns

# Taramayı Başlatma
grpcurl -plaintext -d '{"earfcns": [1300], "gain": 42}' localhost:50051 sdr_worker.SDRWorkerService/StartScan
```

### 2. ZMQ Real-time Event İzleme (Python SUB Örneği)

Real-time yayınlanan tarama ilerlemelerini ve SIB decode olaylarını dinlemek için basit bir Python abonesi (subscriber):

```python
import zmq

context = zmq.Context()
socket = context.socket(zmq.SUB)
socket.connect("tcp://localhost:5556")

# İlgilendiğimiz SDR seri numarasına göre filtreleme yapıyoruz
serial = "1DBB4CC5EE717D"
socket.setsockopt_string(zmq.SUBSCRIBE, f"sdr_{serial}_scan_progress")
socket.setsockopt_string(zmq.SUBSCRIBE, f"sdr_{serial}_health")

print(f"📡 SDR {serial} olay akışı izleniyor...")
while True:
    message = socket.recv_string()
    topic, payload = message.split(" ", 1)
    print(f"[{topic}] -> {payload}")
```
