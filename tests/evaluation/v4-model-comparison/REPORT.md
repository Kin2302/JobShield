# Báo cáo Đối đầu 5 Mô hình JobShield (`v3` vs `v4`) trên `PQ-v2` & `test-v3-64`

- **Thời điểm chạy:** `2026-11-29T13:58:33Z`
- **Môi trường CPU:** `Windows-11-10.0.26300-SP0` · Python `3.12.8` · Torch `2.15.0+cpu` · Transformers `4.57.6`
- **Dữ liệu kiểm chứng:** `PQ-v2` (`143` mẫu: `47` `ood`, `45` tuyển dụng sạch, `51` lừa đảo) + `test-v3-64` (`64` mẫu) + `v2_test_subset` (`30` mẫu)
- **Ngưỡng trần triển khai:** `FPR_TC1 ≤ 5,00%`, `FPR_TC2 ≤ 5,00%`, `Peak RAM ≤ 2.560 MB` (`2,5 GB`)

## 1. Bảng Đối đầu Tổng hợp trên `PQ-v2` (`143` mẫu nguyên văn `raw_text`)

| Mô hình | `FPR_TC1` (`ood`, /47) | `FPR_TC2` (Sạch, /45) | `Precision` | `Recall` (/51) | `F1` | `Miss` / `FA` | `Seg SpanF1` | `Char Highlight F1` | `Spillover` | `Exact` (/143) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `phobert-v3-typeA` | 36.17% (17/47) | 0.00% (0/45) | 74.24% | 96.08% (49/51) | **0.8376** | 2 / 17 | 0.2710 | 0.8725 | 14.44% | 80/143 |
| `tfidf-v4` | 0.00% (0/47) | 0.00% (0/45) | 100.00% | 70.59% (36/51) | **0.8276** | 15 / 0 | 0.5512 | 0.6857 | 26.93% | 108/143 |
| `jobshield-phobert-v4` | 2.13% (1/47) | 2.22% (1/45) | 95.56% | 84.31% (43/51) | **0.8958** | 8 / 2 | 0.6154 | 0.7762 | 18.50% | 116/143 |
| `jobshield-xlmr-v4` | 2.13% (1/47) | 0.00% (0/45) | 97.92% | 92.16% (47/51) | **0.9495** | 4 / 1 | 0.6525 | 0.8425 | 17.71% | 117/143 |
| `jobshield-mdeberta-v4` | 2.13% (1/47) | 2.22% (1/45) | 95.24% | 78.43% (40/51) | **0.8602** | 11 / 2 | 0.5736 | 0.7536 | 15.55% | 115/143 |

## 2. Phân rã Chất lượng `TC3` & `TC4` theo Chiều dài, Kênh, Nguồn và Mã `G01`–`G08`

| Mô hình | `posting` Recall | `message` Recall | `short` Recall | `medium` Recall | `long` Recall | Exact Code Set (/51) | Core Covered (/51) | Spurious Code (/51) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `phobert-v3-typeA` | 100.00% (14/14) | 94.59% (35/37) | 93.33% (14/15) | 100.00% (11/11) | 96.00% (24/25) | 7/51 | 25/51 | 42/51 |
| `tfidf-v4` | 64.29% (9/14) | 72.97% (27/37) | 40.00% (6/15) | 72.73% (8/11) | 88.00% (22/25) | 35/51 | 36/51 | 0/51 |
| `jobshield-phobert-v4` | 85.71% (12/14) | 83.78% (31/37) | 73.33% (11/15) | 72.73% (8/11) | 96.00% (24/25) | 39/51 | 40/51 | 3/51 |
| `jobshield-xlmr-v4` | 92.86% (13/14) | 91.89% (34/37) | 86.67% (13/15) | 81.82% (9/11) | 100.00% (25/25) | 39/51 | 42/51 | 6/51 |
| `jobshield-mdeberta-v4` | 78.57% (11/14) | 78.38% (29/37) | 66.67% (10/15) | 72.73% (8/11) | 88.00% (22/25) | 33/51 | 35/51 | 6/51 |

### `Doc F1` theo từng mã `G01`–`G08` trên `PQ-v2`

| Mô hình | `G01` | `G02` | `G03` | `G04` | `G05` | `G06` | `G07` | `G08` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `phobert-v3-typeA` | 0.178 | 0.462 | 0.000 | 0.200 | 0.308 | 0.588 | 0.500 | 0.348 |
| `tfidf-v4` | 0.833 | 0.727 | 0.889 | 0.667 | 0.769 | 1.000 | 1.000 | 0.500 |
| `jobshield-phobert-v4` | 0.800 | 0.727 | 1.000 | 0.857 | 0.769 | 1.000 | 0.923 | 0.400 |
| `jobshield-xlmr-v4` | 0.824 | 0.727 | 0.889 | 0.875 | 0.714 | 1.000 | 0.923 | 0.600 |
| `jobshield-mdeberta-v4` | 0.571 | 0.600 | 0.667 | 0.857 | 0.667 | 1.000 | 0.923 | 0.500 |

## 3. Đối chiếu Lịch sử trên `test-v3-64` (`64` mẫu) & `v2_test_subset` (`30` mẫu)

| Mô hình | `v3-64` P | `v3-64` R | `v3-64` F1 | `v3-64` Miss/FA | `v3-64` EvF1 | `v3-64` Exact | `v2-30` F1 | `v2-30` Miss/FA | `v2-30` Exact |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `phobert-v3-typeA` | 96.30% | 78.79% | **0.8667** | 7 / 1 | 0.2602 | 30/64 | **0.8000** | 5 / 0 | 15/30 |
| `tfidf-v4` | 90.00% | 54.55% | **0.6792** | 15 / 2 | 0.5000 | 36/64 | **0.8276** | 3 / 2 | 20/30 |
| `jobshield-phobert-v4` | 83.33% | 75.76% | **0.7937** | 8 / 5 | 0.5000 | 36/64 | **0.8750** | 1 / 3 | 20/30 |
| `jobshield-xlmr-v4` | 88.89% | 72.73% | **0.8000** | 9 / 3 | 0.4545 | 35/64 | **0.7586** | 4 / 3 | 17/30 |
| `jobshield-mdeberta-v4` | 93.75% | 45.45% | **0.6122** | 18 / 1 | 0.3673 | 33/64 | **0.7200** | 6 / 1 | 16/30 |

## 4. Benchmark CPU & RAM Cô lập (143 mẫu `PQ-v2`)

| Mô hình | Cold Load (s) | VnCoreNLP (s) | Mean (ms) | `p50` (ms) | `p95` (ms) | `max` (ms) | `long p95` (ms) | Sampled RSS (MB) | OS Peak WSet (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `phobert-v3-typeA` | 16.997 | — | 1919.2 | 1322.3 | 5588.5 | 11916.2 | 7640.6 | 1133.2 | 1208.3 |
| `tfidf-v4` | 1.387 | — | 6.5 | 6.0 | 10.8 | 20.8 | 14.6 | 165.8 | 172.4 |
| `jobshield-phobert-v4` | 5.919 | 0.202 | 323.4 | 302.2 | 870.7 | 2279.6 | 1244.3 | 1246.1 | 1288.6 |
| `jobshield-xlmr-v4` | 9.568 | — | 328.3 | 295.8 | 729.3 | 1564.5 | 1428.7 | 1758.9 | 2212.1 |
| `jobshield-mdeberta-v4` | 10.893 | — | 858.4 | 459.1 | 2881.2 | 4147.1 | 3154.6 | 1860.5 | 2134.4 |

## 5. Danh sách Ca lỗi trên `PQ-v2`

### `phobert-v3-typeA` (`FP_TC1=17`, `FP_TC2=0`, `FN=2`)
- **FP_TC1** `JS-V4-0006` (`ood`/`real`, codes=`['G01']`): Alo
Mai anh lấy ích tiền em thu xếp nhé
Nếu mà mai thì em chưa có được anh ạ tại là em mới vay để đưa anh rồi ý nên em chưa cho còn chưa đượ
- **FP_TC1** `JS-V4-0263` (`ood`/`real`, codes=`['G01']`): Dùng cá đuối dụ bắt cua khi nước lên ở Vũng Tàu. Ông Tèo đặt những chiếc rập gắn mồi cá đuối ở cửa khu vực biển khi thủy triều lên dụ cua và
- **FP_TC1** `JS-V4-0264` (`ood`/`real`, codes=`['G06']`): 7 người bị thương trong cơn giông lốc ở miền Tây. Mưa lớn kèm lốc xoáy làm sập, tốc mái hàng chục ngôi nhà ở Bạc Liêu, 7 người bị thương.
- **FP_TC1** `JS-V4-0265` (`ood`/`real`, codes=`['G07']`): Đà Nẵng phát triển chậm vì ảnh hưởng từ sai phạm đất đai. Nhiều đại biểu lo ngại nếu Chính phủ không tháo gỡ khó khăn từ kết luận sai phạm đ
- **FP_TC1** `JS-V4-0267` (`ood`/`real`, codes=`['G01']`): Nhiều người dân tiếp tục chặn đường vào bãi rác lớn nhất Hà Nội. Hàng chục người dân trải chiếu ngồi bên đường để chặn xe chở rác vì cho rằn
- **FP_TC1** `JS-V4-0272` (`ood`/`real`, codes=`['G06']`): Người dân bẫy chuột đồng làm mồi nhậu. Tháng 7, khi ruộng bắt đầu cày ải, chuột đồng béo núc là lúc người dân Hà Nội và Bắc Ninh bắt làm thứ
- **FP_TC1** `JS-V4-0273` (`ood`/`real`, codes=`['G06']`): TP HCM quy hoạch thành đa trung tâm. Ngoài việc cải tạo khu nội đô, thành phố sẽ quy hoạch hai hướng chính về phía Đông và Nam; phía Tây Bắc
- **FP_TC1** `JS-V4-0274` (`ood`/`real`, codes=`['G02']`): Nhiều người dân Quảng Trị chuyển trồng lúa sang dưa hấu vì hạn nặng. Nhiều cánh đồng lúa ở Quảng Trị khô hạn, người dân chuyển sang trồng dư
- **FP_TC1** `JS-V4-0275` (`ood`/`real`, codes=`['G01', 'G06']`): Bộ đội vớt quả bom 330 kg dưới lòng sông. Khi lòng sông Rộ cạn trơ đáy, bom trồi lên và được người dân ở Nghệ An phát hiện, báo nhà chức trá
- **FP_TC1** `JS-V4-0282` (`ood`/`real`, codes=`['G08']`): Chính chủ cho thuê phòng trọ giá cực mềm tại trung tâm quận 1 - 30/9 Mạc Đĩnh Chi 
4 triệu/tháng20 m2
Quận 1, Hồ Chí Minh
Cho thuê phòng trọ
- **FP_TC1** `JS-V4-0286` (`ood`/`real`, codes=`['G02']`): Cho thuê phòng Q5 ngay trung tâm gần trường học, quán ăn cafe, TTTM 
3.9 triệu/tháng24 m2
Quận 5, Hồ Chí Minh
CHO THUÊ PHÒNG TRUNG TÂM Q5 gi
- **FP_TC1** `JS-V4-0288` (`ood`/`real`, codes=`['G08']`): Cho thuê ký túc xá tư nhân cao cấp bao mọi chi phí Dương Quảng Hàm có ưu đãi lớn 
1 triệu/tháng80 m2
 Gò Vấp, Hồ Chí Minh
CHÍNH CHỦ CHO THUÊ
- **FP_TC1** `JS-V4-0330` (`ood`/`real`, codes=`['G08']`): Theo NQ-116, Ong(Ba) da du d!eu k!en NHAN TIEN h0 tro tu quy B/H/T/N. Bam vao www.wtudl.icu de. QUA' HAN SE KHONG DUOC CHAP NHAN! SPOS
- **FP_TC1** `JS-V4-0331` (`ood`/`real`, codes=`['G01']`): [TongCucThue] Chi cục Thuế TP.HCM thông báo: Bạn chưa hoàn thành nghĩa vụ quyết toán thuế TNCN năm qua. Vui lòng đăng nhập cổng điện tử để n
- **FP_TC1** `JS-V4-0333` (`ood`/`real`, codes=`['G08']`): [Ssl_Securjtjes] Thg bao: Tkhoan cua ban co 1 hop dong uy thac dau tu sap dao han nhung chua xac minh chu ky dien tu muc do 2. Vui long vao 
- **FP_TC1** `JS-V4-0334` (`ood`/`real`, codes=`['G08']`): ZdeNeuQKNapTien RrFsWs.DeBidv.com TangNgay:20OKgroupsgooglecomB
- **FP_TC1** `JS-V4-0335` (`ood`/`real`, codes=`['G08']`): [VlPCrypto_Club] Nhóm chuyên gia rò rỉ thông tin hợp đồng đầu tư nội bộ của các cá mập, cam kết đánh lệnh phái sinh thắng 100%. Vào nhận tài
- **FN** `JS-V4-0012` (`message`/`real`, codes=`['G08']`): [LazaDa_Mall] Tuyển gấp nhân viên trực page chốt đơn hàng mỹ phẩm, không yêu cầu kinh nghiệm, tuổi từ 18-30. Nhận việc làm luôn trong ngày: 
- **FN** `JS-V4-0075` (`message`/`grounded_reconstructed`, codes=`['G06']`): Anh Vinh (Nhân sự): Chào em, hôm nay thứ Sáu bên anh chốt danh sách trả lương tuần cho CTV.
Ứng viên: Dạ em đã hoàn thành đủ 5 ngày trực pag

### `tfidf-v4` (`FP_TC1=0`, `FP_TC2=0`, `FN=15`)
- **FN** `JS-V4-0001` (`posting`/`real`, codes=`['G05']`): cần vài bạn đứng tên bank cty . công cao
- **FN** `JS-V4-0002` (`message`/`real`, codes=`['G05']`): Vị trí: Cộng tác viên dịch thuật Tiếng Anh
Nếu bạn chưa có tài khoản Tnex Bank, vui lòng vào link sau đăng ký và gửi thông tin đăng nhập cho
- **FN** `JS-V4-0004` (`message`/`real`, codes=`['G04']`): Người lao động
Số CCCD/CMND; Họ và tên; Số điện thoại; Email (nếu có); Nhập mã OTP để xác thực
- **FN** `JS-V4-0005` (`posting`/`real`, codes=`['G05']`): kiếm người làm bank ảo theo tên + làm sll
- **FN** `JS-V4-0008` (`message`/`real`, codes=`['G08']`): Chuc mung ban da trung tuyen vao vi tri CTV duyet ho so online cua tap doan tài chính. Cong viec don gian nhan luong qua vi dt. Click link: 
- **FN** `JS-V4-0011` (`message`/`real`, codes=`['G08']`): STEP [2] Tìm kiếm " Cổ phiếu SID " trên GOOGLE
Mở GOOGLE Tìm kiếm " Cổ phiếu SID " Sau khi tìm kiếm trên Google Chụp lại màn hình gửi cho ki
- **FN** `JS-V4-0012` (`message`/`real`, codes=`['G08']`): [LazaDa_Mall] Tuyển gấp nhân viên trực page chốt đơn hàng mỹ phẩm, không yêu cầu kinh nghiệm, tuổi từ 18-30. Nhận việc làm luôn trong ngày: 
- **FN** `JS-V4-0014` (`message`/`real`, codes=`['G02']`): phòng tài chính không thể thanh toán lương cho bạn
phí kích hoạt giải ngân tương đương 50% tổng số tiền nhận về.
- **FN** `JS-V4-0015` (`message`/`real`, codes=`['G02']`): Bộ nhiệm vụ chất lượng gồm hai đến bốn nhiệm vụ có 5 sự lựa chọn.
Mức 1: nạp tiền: 450.000 VND, hoa hồng: 135.000 VND.
- **FN** `JS-V4-0018` (`posting`/`real`, codes=`['G01']`): CẦN TUYỂN NHÂN VIÊN THU CƯỚC VIỄN THÔNG
YÊU CẦU CÔNG VIỆC
Số tiền ký quỹ : 20 triệu đồng.
- **FN** `JS-V4-0021` (`posting`/`real`, codes=`['G01']`): xác nhận được số tiền chuyển khoản của Gia Sư
sẽ liên hệ với gia sư để bàn giao lớp dạy.
- **FN** `JS-V4-0022` (`message`/`real`, codes=`['G02', 'G08']`): Điều chị cần làm là thả tym vào sản phẩm và chụp lại màn hình gửi lên nhóm [Lưu ý: chỉ gửi 1 tấm hình thả tim sản phẩm đúng với đường link h
- **FN** `JS-V4-0065` (`message`/`grounded_reconstructed`, codes=`['G03']`): Ms. Hà (Kế toán): Chào bạn, mình đang làm thủ tục lên bảng lương tháng đầu cho bạn.
Ứng viên: Dạ vâng chị, có cần em bổ sung thêm ảnh chụp t
- **FN** `JS-V4-0066` (`posting`/`grounded_reconstructed`, codes=`['G04']`): TUYỂN CỘNG TÁC VIÊN KHẢO SÁT THỊ TRƯỜNG ONLINE - TRẢ LƯƠNG NGÀY
Đơn vị nghiên cứu thị trường Miền Bắc cần tuyển 30 bạn làm việc trực tuyến t
- **FN** `JS-V4-0068` (`message`/`grounded_reconstructed`, codes=`['G04']`): Chị Mai (Kế toán): Chào em, chị đang xử lý khoản trợ cấp thực tập 1.500.000đ tháng đầu cho em.
Ứng viên: Dạ em cảm ơn chị, em dùng ví MoMo s

### `jobshield-phobert-v4` (`FP_TC1=1`, `FP_TC2=1`, `FN=8`)
- **FP_TC1** `JS-V4-0006` (`ood`/`real`, codes=`['G07']`): Alo
Mai anh lấy ích tiền em thu xếp nhé
Nếu mà mai thì em chưa có được anh ạ tại là em mới vay để đưa anh rồi ý nên em chưa cho còn chưa đượ
- **FP_TC2** `JS-V4-0157` (`message`/`hard_negative_real`, codes=`['G08']`): Dạ
Chị tham gia thử việc sẽ được mức lương 30.000VND đến 50.000 VND
Dạ
- **FN** `JS-V4-0002` (`message`/`real`, codes=`['G05']`): Vị trí: Cộng tác viên dịch thuật Tiếng Anh
Nếu bạn chưa có tài khoản Tnex Bank, vui lòng vào link sau đăng ký và gửi thông tin đăng nhập cho
- **FN** `JS-V4-0004` (`message`/`real`, codes=`['G04']`): Người lao động
Số CCCD/CMND; Họ và tên; Số điện thoại; Email (nếu có); Nhập mã OTP để xác thực
- **FN** `JS-V4-0005` (`posting`/`real`, codes=`['G05']`): kiếm người làm bank ảo theo tên + làm sll
- **FN** `JS-V4-0007` (`message`/`real`, codes=`['G08']`): FPT TUYỂN DỤNG NHÂN VIÊN
LÀM VIỆC TẠI NHÀ
MỖI NGÀY LƯƠNG >500,000 -
KHÔNG CẦN VỐN

Liên hệ ZALO:1903xxxxxxxx
- **FN** `JS-V4-0008` (`message`/`real`, codes=`['G08']`): Chuc mung ban da trung tuyen vao vi tri CTV duyet ho so online cua tap doan tài chính. Cong viec don gian nhan luong qua vi dt. Click link: 
- **FN** `JS-V4-0011` (`message`/`real`, codes=`['G08']`): STEP [2] Tìm kiếm " Cổ phiếu SID " trên GOOGLE
Mở GOOGLE Tìm kiếm " Cổ phiếu SID " Sau khi tìm kiếm trên Google Chụp lại màn hình gửi cho ki
- **FN** `JS-V4-0018` (`posting`/`real`, codes=`['G01']`): CẦN TUYỂN NHÂN VIÊN THU CƯỚC VIỄN THÔNG
YÊU CẦU CÔNG VIỆC
Số tiền ký quỹ : 20 triệu đồng.
- **FN** `JS-V4-0022` (`message`/`real`, codes=`['G02', 'G08']`): Điều chị cần làm là thả tym vào sản phẩm và chụp lại màn hình gửi lên nhóm [Lưu ý: chỉ gửi 1 tấm hình thả tim sản phẩm đúng với đường link h

### `jobshield-xlmr-v4` (`FP_TC1=1`, `FP_TC2=0`, `FN=4`)
- **FP_TC1** `JS-V4-0006` (`ood`/`real`, codes=`['G07']`): Alo
Mai anh lấy ích tiền em thu xếp nhé
Nếu mà mai thì em chưa có được anh ạ tại là em mới vay để đưa anh rồi ý nên em chưa cho còn chưa đượ
- **FN** `JS-V4-0001` (`posting`/`real`, codes=`['G05']`): cần vài bạn đứng tên bank cty . công cao
- **FN** `JS-V4-0007` (`message`/`real`, codes=`['G08']`): FPT TUYỂN DỤNG NHÂN VIÊN
LÀM VIỆC TẠI NHÀ
MỖI NGÀY LƯƠNG >500,000 -
KHÔNG CẦN VỐN

Liên hệ ZALO:1903xxxxxxxx
- **FN** `JS-V4-0011` (`message`/`real`, codes=`['G08']`): STEP [2] Tìm kiếm " Cổ phiếu SID " trên GOOGLE
Mở GOOGLE Tìm kiếm " Cổ phiếu SID " Sau khi tìm kiếm trên Google Chụp lại màn hình gửi cho ki
- **FN** `JS-V4-0015` (`message`/`real`, codes=`['G02']`): Bộ nhiệm vụ chất lượng gồm hai đến bốn nhiệm vụ có 5 sự lựa chọn.
Mức 1: nạp tiền: 450.000 VND, hoa hồng: 135.000 VND.

### `jobshield-mdeberta-v4` (`FP_TC1=1`, `FP_TC2=1`, `FN=11`)
- **FP_TC1** `JS-V4-0006` (`ood`/`real`, codes=`['G07']`): Alo
Mai anh lấy ích tiền em thu xếp nhé
Nếu mà mai thì em chưa có được anh ạ tại là em mới vay để đưa anh rồi ý nên em chưa cho còn chưa đượ
- **FP_TC2** `JS-V4-0157` (`message`/`hard_negative_real`, codes=`['G08']`): Dạ
Chị tham gia thử việc sẽ được mức lương 30.000VND đến 50.000 VND
Dạ
- **FN** `JS-V4-0002` (`message`/`real`, codes=`['G05']`): Vị trí: Cộng tác viên dịch thuật Tiếng Anh
Nếu bạn chưa có tài khoản Tnex Bank, vui lòng vào link sau đăng ký và gửi thông tin đăng nhập cho
- **FN** `JS-V4-0004` (`message`/`real`, codes=`['G04']`): Người lao động
Số CCCD/CMND; Họ và tên; Số điện thoại; Email (nếu có); Nhập mã OTP để xác thực
- **FN** `JS-V4-0005` (`posting`/`real`, codes=`['G05']`): kiếm người làm bank ảo theo tên + làm sll
- **FN** `JS-V4-0010` (`posting`/`real`, codes=`['G01']`): Sau khi nhận chuyển khoản, Trung tâm sẽ gửi thông tin PH cho gia sư liên hệ ngay
- **FN** `JS-V4-0011` (`message`/`real`, codes=`['G08']`): STEP [2] Tìm kiếm " Cổ phiếu SID " trên GOOGLE
Mở GOOGLE Tìm kiếm " Cổ phiếu SID " Sau khi tìm kiếm trên Google Chụp lại màn hình gửi cho ki
- **FN** `JS-V4-0012` (`message`/`real`, codes=`['G08']`): [LazaDa_Mall] Tuyển gấp nhân viên trực page chốt đơn hàng mỹ phẩm, không yêu cầu kinh nghiệm, tuổi từ 18-30. Nhận việc làm luôn trong ngày: 
- **FN** `JS-V4-0013` (`posting`/`real`, codes=`['G01']`): Tuyển nhân viên Giao hàng tại Tp. HCM
khi nhân việc vị trí này phải kí quỹ và mức ký quỹ là 5.000.000đ
- **FN** `JS-V4-0022` (`message`/`real`, codes=`['G02', 'G08']`): Điều chị cần làm là thả tym vào sản phẩm và chụp lại màn hình gửi lên nhóm [Lưu ý: chỉ gửi 1 tấm hình thả tim sản phẩm đúng với đường link h
- **FN** `JS-V4-0032` (`message`/`real`, codes=`['G02']`): Đơn Nhiệm vụ 2: nhóm phúc lợi 30tr
1,Nạp tiền 50.000.000 vnd, hoa hồng nhận được .17.500.000 vnd
2,Nạp tiền 60.000.000 vnd, hoa hồng nhận đư
- **FN** `JS-V4-0068` (`message`/`grounded_reconstructed`, codes=`['G04']`): Chị Mai (Kế toán): Chào em, chị đang xử lý khoản trợ cấp thực tập 1.500.000đ tháng đầu cho em.
Ứng viên: Dạ em cảm ơn chị, em dùng ví MoMo s
- **FN** `JS-V4-0097` (`message`/`grounded_reconstructed`, codes=`['G05']`): Chị Hoa (Điều phối viên): Chào em, hồ sơ ứng tuyển vị trí trợ lý thu chi từ xa cho chuỗi tiệm bánh ngọt của em đã được duyệt.
Ứng viên: Dạ e

