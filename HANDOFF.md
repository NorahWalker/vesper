# Bàn giao: Vesper (Emma Walker)

Cập nhật lần cuối: 26/12/2026. Thư mục dự án: `D:\GTA 67\Emma AI` (Git repo: `https://github.com/NorahWalker/vesper`, private, nhánh `main`).

File này dành cho người tiếp tục làm Emma, là bạn hoặc một phiên Claude mới. Cách dùng Emma hằng ngày nằm trong [README.md](README.md).

## 1. Tình trạng hiện tại

- Emma chạy được, mọi phần đã nối xong, không có việc nào đang làm dở.
- 412 bài kiểm thử tự động đều đạt (350 bài cũ + 49 bài trong `tests/test_reflex_suite.py` + 13 bài kiểm thử đa trang web và tự sửa lỗi trong `tests/test_self_correct.py`).
- Đã thử với chuột phím thật trong một cửa sổ thử riêng: 9/9 phần đúng.
- **Chưa thử:** mic thật với giọng của bạn cho các tính năng mới, và app thật (Premiere, Illustrator, tua video). Chi tiết ở mục 7.
- Emma đang tắt. Mở bằng **Start Emma.cmd**, chờ khoảng 10–20 giây, bấm **Ctrl phải** để bật mic.

### Việc nên làm đầu tiên khi quay lại

1. Mở Emma, nói vài lệnh bằng mic thật, có cả câu nói với người khác.
2. Ghi lại nguyên văn câu nào Emma nghe sai, trả lời nhầm hoặc bỏ qua nhầm, và lúc đó đang mở app gì.
3. Thử một việc dựng phim nhỏ trong Premiere trên một project nháp.
4. Đưa danh sách lỗi cho phiên làm việc mới, kèm file này và `data\emma.log`.

## 2. Những điều bạn đã quyết định

Đừng đổi các điểm này nếu bạn chưa yêu cầu.

| Chủ đề | Quyết định |
|---|---|
| Kết nối | Emma không nối thẳng vào app hay AI nào. Muốn làm việc với AI khác thì mở cửa sổ của nó và gõ. Ngoại lệ duy nhất là bộ não Google Antigravity |
| Bộ não | Mặc định Gemini Hydrogen, việc khó dùng Orchestrator (Neon). Không tự đổi model để lấy tốc độ |
| Ngôn ngữ | Bạn nói tiếng Việt hoặc tiếng Anh, Emma luôn trả lời bằng tiếng Anh. Không xưng "chị" |
| Giọng | Breeze TTS 2, bạn đã duyệt ("ổn rồi"). Không có chức năng nghe thử hay chọn giọng |
| Mic | Ctrl phải để bật/tắt |
| Giao diện | Theo màu Onyx (Midnight Sapphire), sang trọng, không rẻ tiền |
| Tốc độ | Phản ứng ngay như Skydive; được dùng thêm bộ nhớ máy để đạt điều đó |
| Chuẩn so sánh | [Video giới thiệu Skydive](https://www.youtube.com/watch?v=suIHOhNhgao): đủ khả năng, trí tuệ và tốc độ như trong đó |
| Người nghe | Emma tự hiểu câu nào nói với mình, không bắt gọi tên trước mỗi câu |
| Mở project | Mở file theo đường dẫn, không dò bấm qua cửa sổ |
| Game | Không đụng game có chống gian lận. Chơi nhanh chỉ cho game 2D đơn giản, không để lấy điểm bảng xếp hạng |
| Tiện ích thêm | Được tự thêm, nhưng phải liệt kê để bạn có thể bỏ |
| Tải về | Phải hỏi trước, nêu tên file, nguồn và dung lượng |

## 3. Emma làm được gì

| Khả năng | Ví dụ câu nói | Xử lý ở đâu |
|---|---|---|
| Lệnh tức thì | "cuộn xuống", "hoàn tác", "mở Premiere" | Trên máy |
| Mở project theo tên | "mở project another create" | Trên máy |
| Bấm nút theo tên | "bấm vào Export" | Trên máy |
| Vừa trỏ vừa nói | "copy icon này rồi paste vào timeline này" | Trên máy, hoặc bộ não |
| Hiểu câu nào nói với mình | (tự động) | Câu rõ: trên máy. Câu mơ hồ: bộ não |
| Chơi nhanh | "chơi 2048 nhanh đi", "bắn mấy cái màu đỏ này" | Vòng lặp chạy trên máy |
| Gọi từng phím | "left, down, left" | Trên máy, khi cửa sổ phía trước là game hoặc Emma vừa bấm phím giúp bạn trong 30 giây trước |
| Viết, vẽ lên màn hình | "viết hello lên màn hình" | Bộ não; đổi màu, cỡ và xóa thì trên máy |
| Đọc cho gõ | "gõ theo lời tôi", kết thúc bằng "that's it" | Trên máy |
| Theo dõi cuộc nói chuyện | "nghe tụi tôi nói rồi vẽ sơ đồ" | Bộ não, sau mỗi đoạn |
| Lặp đúng nhịp | "bấm phím phải mỗi giây một lần, 30 lần" | Bộ não đặt lịch, máy tự chạy |
| Canh màn hình rồi làm | "khi nào xuất xong thì bấm phím cách" | Bộ não xem ảnh, máy làm bước đã hẹn |
| Nhìn bạn làm rồi làm theo | "nhìn tôi làm nhé", "làm lại 10 lần" | Trên máy |
| Việc cần suy nghĩ | đọc tài liệu, sửa code, soạn mail, dựng phim | Bộ não |

## 4. Cách Emma hoạt động

```
mic -> ears.py -> hearing.py (chữ) -> app.py heard()
                                        |
                     addressed.py: nói với Emma? (rõ / không / chưa chắc)
                                        |
        instant.py: lệnh biết sẵn? -> làm ngay trên máy
                                        | không
        brain.py -> agy.py (Antigravity CLI) -> Google
                                        |
        live.py: chữ trả lời chảy về tới đâu làm tới đó
             |                          |
        dòng bắt đầu bằng ">"      phần còn lại
        acts.py -> inputs.py       tts.py (giọng nói)
```

- **Bộ não trả lời bằng chữ.** Dòng bắt đầu bằng `>` là một bước, được làm ngay khi dòng đó viết xong. Phần còn lại được đọc thành tiếng.
- **Các bước có sẵn:** `click`, `double`, `move`, `drag`, `scroll`, `type`, `paste`, `press`, `open`, `focus`, `wait`, `settle`, `ink`, `every`, cùng `look`, `zoom`, `confirm`, `not for me`.
- **Công cụ của bộ não** (`tools.py`): `show`, `set_preferences`, `remember`, `clipboard`, `read`, `hard_task`, `jobs`, `watch`, `demo`, `follow`, `play`.
- **Câu mơ hồ:** đi qua bộ não với ghi chú "có thể không phải nói với bạn". Trên màn hình không có gì thay đổi cho tới khi bộ não quyết định; nếu không phải cho Emma thì nó trả lời `> not for me`.
- **Nói tiếp sau khi ngừng:** Emma bắt đầu nghĩ sau khoảng 0,4 giây im lặng. Bạn nói tiếp thì `Live.hold` giữ lại mọi bước và lời nói, rồi ghép hai câu làm một.
- **Chơi nhanh:** bộ não chỉ chọn game và vùng chơi, sau đó `games/play.py` tự nhìn và bấm.

### Bản đồ file

| File | Việc |
|---|---|
| `emma/app.py` | Trung tâm: nhận câu nói, xếp hàng việc, gọi các phần khác. Đọc file này trước |
| `emma/addressed.py` | Câu này có nói với Emma không |
| `emma/instant.py` | Mẫu câu của các lệnh không cần bộ não |
| `emma/prompt.py` | Lời dặn cho bộ não (tính cách, cách làm việc, giới hạn) |
| `emma/brain.py`, `emma/agy.py` | Nói chuyện với Antigravity CLI, cổng cấp quyền công cụ |
| `emma/live.py` | Thực hiện câu trả lời trong lúc nó đang được viết |
| `emma/acts.py` | Ngôn ngữ các bước và cách làm từng bước |
| `emma/tools.py`, `emma/toolserver.py` | Công cụ cho bộ não, chỉ mở trên máy này |
| `emma/safety.py` | Việc gì phải hỏi trước |
| `emma/games/` | `play.py` vòng lặp chơi, `sight.py` nhìn hình và số, `solver.py` tính nước 2048 |
| `emma/ink.py`, `emma/glass.py` | Chữ và hình trên màn hình: dữ liệu, và cửa sổ trong suốt để vẽ |
| `emma/demo.py` | Ghi và lặp lại thao tác; lớp `Guard` nhận ra khi bạn giành lại chuột |
| `emma/places.py` | Danh sách project và file gần đây |
| `emma/voice/` | `ears.py` mic, `hearing.py` nhận dạng giọng nói, `tts.py` và `breeze.py` giọng nói, `engine.py` chạy audio.cpp |
| `emma/win/` | `screen.py` mắt, `reading.py` đọc chữ, `inputs.py` chuột phím, `pointer.py` chỗ đang trỏ, `windows.py` cửa sổ |
| `emma/ui.py`, `orb.py`, `panel.py`, `theme.py`, `cursor.py` | Giao diện và con trỏ chuột ảo Midnight Sapphire của Emma |
| `emma/config.py` | Cài đặt và giá trị mặc định |
| `emma/check.py` | Chạy bởi **Kiem tra Emma.cmd** |

### Thư mục khác

| Thư mục | Nội dung |
|---|---|
| `data\` | Cài đặt (`settings.json`), nhật ký (`emma.log`), 16 lượt nói gần nhất, danh sách project |
| `models\` | 6,9 GB: Breeze, Qwen3-ASR, Gipformer, Kokoro |
| `voice_engine\` | 1,2 GB: audio.cpp cho Windows CUDA |
| `agy\` | 320 MB: Antigravity CLI |
| `.venv\` | 3,3 GB: Python 3.12 và thư viện |
| `dev\` | Kịch bản thử và bản sao lưu mã nguồn, xem mục 8. Emma không cần thư mục này để chạy |

## 5. Số đo

Đo trên máy này. Khi máy đang render hoặc OnyxCore đang chạy thì sẽ chậm hơn.

| Việc | Thời gian hoặc kết quả |
|---|---|
| Lệnh tức thì, tính từ khi nói xong | 0,42–0,64 giây |
| Gọi phím "left, down, left" | Phím đầu sau 0,42 giây |
| Đọc cho gõ | Khoảng 0,56 giây mỗi câu |
| Bấm nút theo tên (gõ lệnh, chuột thật) | 0,76 giây |
| Việc cần suy nghĩ, tới bước đầu tiên | 2–3,5 giây, có lúc lâu hơn |
| Quyết định câu mơ hồ có phải cho Emma không | 2–3,5 giây |
| Viết lên màn hình | 3–4 giây; đổi màu, cỡ và xóa thì gần như ngay |
| Canh màn hình rồi làm | 2,5–3,7 giây sau sự kiện, có lần 5,4 |
| Vẽ theo cuộc nói chuyện | 4–5 giây sau mỗi đoạn |
| 2048 có hiệu ứng | 28 nước trong 8 giây (cửa sổ thật); trang play2048.co: 197 nước trong 30 giây |
| Bắn mục tiêu đứng yên (cửa sổ thật) | 36 trúng, 0 trượt trong 4 giây |
| Bắn mục tiêu di chuyển 300 px/giây (cửa sổ thật) | 69 trúng, 2 trượt trong 4 giây |
| Bắn mục tiêu 700 px/giây (giả lập) | 85 trúng, 42 trượt: khoảng một phần ba bị trượt |
| Ô sáng theo thứ tự | 5/5 vòng |
| 25 số theo thứ tự | 25/25 trong 2,8 giây |
| Phân biệt câu nói với Emma | 60/60 câu thử, sau khi sửa một câu sai ở lần đầu |

Bộ 60 câu này đã dùng để chỉnh lời dặn, nên con số 60/60 không chứng minh Emma sẽ luôn đúng với câu mới.

Tai và giọng cần khoảng 7 GB bộ nhớ card đồ họa. Thiếu chỗ thì Emma tạm dùng Whisper để nghe và Kokoro để nói.

## 6. Giới hạn không sửa được bằng code của Emma

- **So sánh kỹ thuật với Skydive:** Skydive dùng stream video H.264 + audio token liên tục qua WebSocket thẳng vào GPT-6.1 Terra trên cloud. Antigravity CLI (`agy.exe acp`) không mở giao thức stream video/audio thô liên tục mà nhận từng lượt chữ + ảnh JPEG. Để tiệm cận trải nghiệm Skydive, Emma kết hợp: tai streaming `partial_transcribe` (mỗi 360 ms) + chụp màn hình sớm (`_look_early`) ngay giữa câu nói, bộ máy thị giác thích ứng không phụ thuộc trang web (`play.py`), và vòng phản hồi tự kiểm tra lỗi (`live.py`, `acts.py`, `prompt.py`).
- **Chạy full local trên máy này (RTX 3060 12 GB):** Tai (Qwen3-ASR 1.7B) và giọng nói (Breeze TTS 2) đã chiếm ~7 GB VRAM, chỉ còn ~4,2–5,2 GB VRAM trống. Một model thị giác–ngôn ngữ 3–4B chạy vừa chỗ trống này không thể đạt độ thông minh và đọc màn hình ngang Skydive hay Gemini Hydrogen. Vì vậy, Emma giữ Antigravity cho việc cần suy nghĩ, còn tốc độ phản xạ, phím tắt, phân biệt câu nói và canh màu đơn giản được xử lý hoàn toàn trên máy (<50 ms).
- **Không chơi được game bắn súng 3D.**
- **Hạn mức Google:** câu mơ hồ, việc canh màn hình và mọi việc cần suy nghĩ đều tính vào hạn mức Antigravity.
- **Riêng tư:** ảnh màn hình và lời nói dạng chữ được gửi tới Google khi cần bộ não. Âm thanh không rời máy. Bật "Chỉ trả lời khi được gọi tên" để giảm số câu được gửi.
- **Giấy phép:** Breeze TTS 2 và Gipformer chỉ cho dùng phi thương mại.

## 7. Chưa kiểm tra

- Mic thật với giọng của bạn cho các tính năng mới. Mình đã thử bằng câu tiếng Anh do máy đọc đưa thẳng vào phần nghe, và bằng lệnh gõ chữ.
- Premiere thật. Mới thử trên ảnh Premiere giả, với chuột phím giả.
- Illustrator, và tua video tới một cảnh được mô tả.
- Giật chuột để giành quyền bằng tay người. Phần này mới có kiểm thử tự động.
- Chơi nhanh trong trình duyệt thật bằng chuột thật. Trang thật mới thử trong trình duyệt ẩn, chuột thật mới thử với game giả.
- Độ chính xác khi có nhạc, tiếng game hoặc nhiều người nói cùng lúc.

## 8. Kiểm thử

Chạy trong PowerShell tại thư mục dự án:

```powershell
.venv\Scripts\python -m pytest -q tests
```

| File | Số bài | Nội dung |
|---|---|---|
| `tests/test_logic.py`, `test_live.py` | 196 | Mẫu câu, an toàn, các bước, tai, cổng quyền |
| `tests/test_flow.py`, `test_talk.py` | 114 | Hàng đợi, nhìn rồi làm theo, câu nói với ai, ink, đọc cho gõ, theo dõi, canh màn hình |
| `tests/test_games.py` | 40 | Chơi nhanh với các game giả trong `tests/arcade.py` |
| `tests/test_reflex_suite.py` | 49 | Bài test phản xạ (`reaction`), aim trainer 30 mục tiêu & `HumanBenchmarkAim`, con trỏ ảo & chuột cùng tồn tại, phân biệt câu nói, thực thi ngay giữa câu (`early_prefix`) |
| `tests/test_self_correct.py` | 13 | Aim trainer đa trang (nền tối + sidebar, nền lưới có nút Start, đổi theme giữa chừng, bị popup che), phản xạ đổi màu bất kỳ & vòng tròn nhỏ, tự dừng khi bật dialog lỗi & tự sửa click lệch trong `Live`/`Actor` |

- `test_games.py` mất khoảng 50 giây và phụ thuộc vào thời gian thực, nên có thể rớt khi máy quá tải. Chạy lại lúc máy rảnh trước khi kết luận là lỗi.
- Các bài này không động vào chuột phím thật và không gọi Google.
- **Kiem tra Emma.cmd** thử từng phần trên máy, có mở mic.

### Kịch bản thử

Nằm trong `dev\scripts\`. Chạy từ thư mục dự án, ví dụ:

```powershell
.venv\Scripts\python dev\scripts\play\try.py num
```

| Lệnh (sau `dev\scripts\`) | Việc | Cần gì |
|---|---|---|
| `real\run.py` | Emma thật trong một cửa sổ thử, 9 phần. Thêm tên phần để chạy riêng, ví dụ `real\run.py 2048,ink` | **Dùng chuột phím thật** khoảng 45 giây, bộ não |
| `e2e.py sky` | Đưa giọng nói vào tai, chuột phím giả. Phần khác: `local`, `quiet`, `words`, `demo`. Riêng `voice`, `doc`, `code` **dùng chuột phím thật** | Card đồ họa, bộ não |
| `sky.py 1` (tới `4`) | Các cảnh trong video Skydive, chuột phím giả | Bộ não |
| `addr\mind.py HELD 0 3` | Câu nào nói với Emma. `HELD` hoặc `DEV`, chạy phần 0 trong 3 phần. Câu mẫu ở `addr\sets.py` | Bộ não |
| `addr\local.py` | Như trên nhưng chỉ phần đoán ngay trên máy | Không |
| `watchthen.py c` | Tốc độ canh màn hình rồi làm | Bộ não |
| `point.py` | Vừa trỏ vừa nói: giọng nói thật vào tai, chuột phím giả | Card đồ họa, bộ não |
| `play\try.py 2048 aim moving seq num` | Chơi nhanh với game giả | Không |
| `play\sight_t2.py learn` | Độ chính xác đọc số với các font trên máy | Không |
| `web\hb.py aim 9441`, `web\play2048.py https://play2048.co/ 9442 anh 30` | Trang game thật trong trình duyệt ẩn | Mạng |
| `inkpic.py anh.png` | Vẽ mẫu chữ và hình của ink ra một ảnh | Không |

- "Bộ não" nghĩa là có gọi Google và tốn hạn mức.
- Cài đặt, nhật ký và ảnh do các kịch bản tạo ra nằm ở `%TEMP%\emma_dev`, không lẫn với `data\` của Emma.
- `dry.py` là phần nền cho `sky.py`, `watchthen.py`, `perm.py`, `point.py` và `addr\mind.py`; `_here.py` giúp mọi kịch bản tự tìm ra dự án.

### Bản sao lưu mã nguồn

Nằm trong `dev\backups\`, chỉ gồm thư mục `emma`:

- `emma_before_play`: trước đợt làm chơi nhanh, ink và phân biệt câu nói.
- `emma_before_0115` và `emma_before_0005`: cũ hơn.

Dự án đã được đưa vào git trên GitHub (`NorahWalker/vesper`, private, bỏ qua `data/`, `models/`, `voice_engine/`, `agy/`, `.venv/` và `dev/backups/`). Các bản sao lưu cũ trong `dev\backups\` vẫn được giữ lại cục bộ để đối chiếu.

## 9. Lưu ý khi sửa code

- **Thêm thuộc tính cho `Host`:** các bài test tạo `Host` giả bằng `Host.__new__`. Thêm thuộc tính mới vào `Host.__init__` thì cũng phải thêm vào hàm `host()` trong `tests/test_flow.py` và chỗ tương ứng trong `tests/test_logic.py`.
- **`hands.begin()` xóa cờ dừng.** Nếu thay nó bằng hàm rỗng khi thử, mọi bước sau đó sẽ bị coi là "đã dừng".
- **Tên công cụ:** Antigravity thỉnh thoảng gọi công cụ của Emma là `pc_` kèm 8 ký tự hex thay vì `pc`. `is_own_tool` trong `agy.py` nhận cả hai. Đừng nới rộng hơn: đây là cổng chặn mọi công cụ khác của CLI.
- **Lời dặn trong `prompt.py`:** sửa xong nên chạy lại `dev\scripts\addr\mind.py`, vì thay đổi nhỏ cũng có thể làm Emma nhận nhầm người nghe.
- **Thử mà không đụng dữ liệu thật:** đặt biến môi trường `EMMA_DATA` sang thư mục khác.
- **Chỉ một Emma chạy được một lúc.** Mở lần hai sẽ tự thoát.
- **Quả cầu và chữ trên màn hình không hiện trong ảnh chụp hay video quay màn hình.** Đây là chủ ý, đừng coi là lỗi khi chụp ảnh để kiểm tra.
- **`never_act_in`** trong `config.py` là danh sách game cấm đụng tới. Emma không tự đổi được danh sách này.
- **OnyxCore** là dự án khác của bạn, hay chiếm card đồ họa. Đừng tắt nó; xem `nvidia-smi` trước khi tin một số đo.
- **Ổ D:** còn khoảng 13 GB trống lúc viết file này.
- **Ghi nhớ cho phiên Claude sau** nằm ở `C:\Users\thanh\.claude\projects\D--GTA-67-Emma-AI\memory\`.

## 10. Hướng làm tiếp

Theo thứ tự mình cho là đáng làm nhất. Chưa việc nào được bắt đầu.

1. **Sửa theo lỗi thật** sau khi bạn dùng mic vài ngày. Phần nghe tiếng Việt lẫn tiếng Anh vẫn là chỗ dễ sai nhất.
   Đã thấy một ví dụ: có lần tai ghi "2048" thành "two thousand forty-eight", nên lệnh chơi 2048 đi qua bộ não thay vì chạy ngay (mẫu câu nằm ở `game()` trong `emma\instant.py`).
2. **Đã đưa dự án vào git** (`https://github.com/NorahWalker/vesper`, private) với `.gitignore` loại trừ `data\`, `models\`, `voice_engine\`, `agy\`, `.venv\` và `dev\backups\`.
3. **Thử và chỉnh cho Premiere thật:** nhảy timecode, cắt, phóng to, xuất file.
4. **Phản ứng nhanh hơn khi canh màn hình:** với điều kiện đơn giản (một chữ, một cửa sổ, một màu xuất hiện hoặc biến mất) có thể kiểm tra ngay trên máy thay vì hỏi bộ não.
5. **Tua video tới cảnh được mô tả,** khả năng trong video Skydive mà Emma chưa được thử.

## 12. Các nâng cấp mới thêm (26/12/2026) — bạn có thể tắt hoặc bỏ nếu muốn

1. **Con trỏ chuột riêng phong cách Midnight Sapphire (`emma/cursor.py`, cài đặt `virtual_cursor`):** Hiện con trỏ mũi tên sapphire có đuôi sáng, vòng gợn sóng màu teal khi bấm và nhãn nhỏ `Emma`; tự ẩn khỏi ảnh chụp màn hình để không che mắt Emma. Bật/tắt trong **Bảng điều khiển -> Trò chuyện** hoặc nói *"ẩn chuột Emma"* / *"hiện chuột Emma"*.
2. **Không dừng khi bạn di chuyển chuột (`coexist_mouse` trong `emma/win/inputs.py`, `emma/demo.py`):** Khi bạn cử động chuột, Emma không còn tự hủy task. Emma di chuyển bằng con trỏ ảo, nhảy chuột thật đúng lúc bấm rồi trả lại ngay vị trí chuột cũ của bạn. Bật/tắt trong **Bảng điều khiển -> Trò chuyện**. Muốn dừng Emma ngay vẫn dùng **Esc hai lần**, bấm chuột giữa vào quả cầu, hoặc nói *"dừng"*.
3. **Chế độ test phản xạ `reaction` và sửa lỗi `targets` (`emma/games/play.py`, `emma/tools.py`):**
   - `reaction`: tự tìm vùng banner màu (`find_reaction_area`), chờ qua màn hình đỏ không bấm sớm, bấm ngay khi chuyển xanh, tự đi hết toàn bộ các vòng (mặc định 5 vòng) rồi mới báo xong và tính trung bình ms; tự phục hồi nếu lỡ bấm sớm ("Too soon!").
   - `targets`: sửa lỗi kẹt/dừng sớm khi mục tiêu hồi sinh lại đúng tọa độ cũ và hạ ngưỡng nhận diện nền xuống `0.40`.
4. **Phân biệt câu nói với Emma nhanh hơn (`emma/addressed.py`, `emma/prompt.py`):** Nhận diện tại chỗ (<1 ms) khi bạn nói *về* Emma ở ngôi thứ ba (*"con Emma này..."*, *"Emma nó..."*), tự nhủ khi im lặng lâu, câu hỏi trực tiếp, bài test phản xạ, và phản hồi nối tiếp ngay sau lượt trước.
5. **Tăng tốc độ phản hồi tức thì (`emma/instant.py`, `emma/app.py`, `emma/tools.py`, `emma/brain.py`, `emma/voice/ears.py`, `emma/voice/hearing.py`):**
   - **Thực thi ngay giữa câu nói (`_on_partial` + `early_prefix`):** Khi bạn đang nói dở câu có lệnh mở app hoặc cuộn trang an toàn ở đầu câu (ví dụ *"mở Microsoft Edge lên để vào trang A..."* hoặc *"cuộn xuống rồi đọc..."*), tai streaming (`partial_transcribe` từ 320 ms, lặp mỗi 360 ms) kích hoạt làm ngay và đồng thời chụp trước màn hình (`_look_early`); khi mở app xong tự hủy ảnh cũ để bộ não thấy app mới, còn phần việc sau vẫn được giữ nguyên.
   - **Thị giác phản xạ thích ứng đa trang web (`emma/games/play.py`):** `detect_play_region` tự cắt bỏ navbar/sidebar trên cả nền tối, sáng và màu; `_Finder` tự hiệu chỉnh lại nền khi đổi theme giữa trận, phát hiện popup/overlay che màn hình (`_Finder.blocked`) hoặc chuỗi click không hiệu quả để gọi bộ não vào sửa thay vì báo xong giả; `_reaction` hỗ trợ cả trang đổi màu bất kỳ (flash sáng/tối) lẫn vòng tròn chỉ thị nhỏ giữa màn hình và tự nhận nút `Start` / `Continue` / `Try again`.
   - **Tự kiểm tra và tự sửa lỗi khép kín (`emma/live.py`, `emma/acts.py`, `emma/prompt.py`):** `Live` tự dừng các bước kế tiếp và gửi ảnh mới cho bộ não ngay khi có dialog lỗi/cảnh báo bất ngờ xuất hiện hoặc khi cú click tạo thay đổi `< 0.0001`; `Actor._found_again` tự tìm lại nút bị lệch nhẹ hoặc đổi chữ hoa/thường.
   - Nhận diện ngay trên máy các lệnh chơi `reaction`, `targets`, `sequence`, `numbers`, và `"two thousand forty-eight"`.
   - Thêm phím tắt desktop: chia cửa sổ trái/phải (`win+left`/`win+right`), toàn màn hình (`f11`), chụp màn hình (`win+shift+s`), phóng to/thu nhỏ/đặt lại trang, tìm trên trang (`ctrl+f`), mở lại tab vừa đóng (`ctrl+shift+t`).
   - `watch` tự kiểm tra điều kiện đổi màu đơn giản ngay trên máy (~15 ms) thay vì hỏi bộ não.
   - Giảm ngưỡng xoay vòng ngữ cảnh `ROTATE_TOKENS` từ `38_000` xuống `26_000` và rút ngắn `patience` cho câu ngắn.
   - **Sửa Aim Trainer (`targets` & `find_hero_banner`):** Tự cắt bỏ thanh menu trắng phía trên của trình duyệt, hạ ngưỡng tương phản xuống `34` cho bia mờ (`#94c3e8` trên `#2b87d1`), ưu tiên hình tròn/vuông đặc thay vì chữ `Remaining` hay icon loa tắt tiếng, và thêm `4ms` ổn định chuột trong `_atomic_at`.

## 11. Mở đầu cho phiên Claude mới

Có thể dán đoạn này:

> Đọc HANDOFF.md và README.md trong thư mục này trước. Emma đã chạy được, đừng viết lại từ đầu và giữ nguyên các quyết định ở mục 2. Đây là những câu Emma làm sai khi tôi dùng thật: …
