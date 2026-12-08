# 流水线与目录契约

这本书不是从空白页开始写的，是从一堆 txt 里拼出来的。下面是从"底本落盘"到"单文件 HTML"的完整路径，按顺序执行即可。命令均为 PowerShell（Windows 无 bash）。

## 一、目录契约

一个合成书项目长这样：

```
<项目根>\
  底本\                      # 原书文件，epub / pdf / mobi，按书名命名，不放进 git
  .work\                     # 抽取产物，不进 git
    <slug>\full_text.txt     # 一本书一份纯文本，行内已合并空白
    <slug>\name.txt          # 该书中文名，校验报表用，可选
  <书名>\<书名>.distill\     # 稿件，00–11 共十二个 md
    00-怎么读.md             # 首行写「本书的判断：……」，再写读法
    对齐表.md                 # 三列：A 书说法 / B 书说法 / 本书说法
    底本.txt                  # 一行一个 slug，写本书真正用了哪几本；零引用会报错
    01..08-*.md              # 正文章
    09..11-*.md              # 附录（速查、术语、底本）
  <书名>\<书名>.html         # 交付物，单文件
  <书名>\build_book.py       # 从 assets 拷入
  <书名>\check_book.py       # 从 scripts 拷入
  <书名>\assets\style.css
  <书名>\assets\app.js
  .tools\                    # 抽取/检索/修补脚本，不进 git
```

`slug` 用短英文（copi、chen、weston），不要用书名拼音全拼——后面每条命令都要敲它。

稿件编号有硬约定：`00` 怎么读、`01`–`08` 正文章、`09` 之后是附录（速查、术语、底本）。生成器按前缀数字排序，附录不进章节目录。

## 二、依赖

Python 3.9+，PDF 需 `pip install pypdf`，epub 用标准库 `zipfile` 即可。截图用本机 Chrome，非必需。

## 三、十条命令

从项目根开始，全部在项目根执行。

**1 抽取全文**

```powershell
python .tools\extract.py "底本\某书.epub"
```

脚本读 `底本\` 下所有文件，逐个写 `.work\<slug>\full_text.txt`，同时打印每本的字数。epub 走 zipfile 解 xhtml，pdf 走 pypdf。抽完先看字数：一本书抽出来不到 5 万字，多半是扫描件没文本层，换版本。

**2 查一句话在不在书里**

```powershell
python .tools\probe.py copi "相干谬误" --n 400 --max 3
```

这是全书最重要的一个命令。任何一句准备加引号的原文，都先 probe 一遍：命中的上下文原样抄下来，别凭记忆改字。`.tools\probe.py` 会把命中位置前后 `--n` 个字符打出来，`--max` 控制最多几条。

**3 切一章出来通读**

```powershell
python .tools\slice.py copi 12000 24000
```

按字符区间截取，写进 `.tools\out\`。定框架之前至少把每本书的核心章节读一遍，读的是原文，不是二手简介。

**4 立判断、建对齐表**

动笔前两件事，缺一件不许写正文：`00` 号文件首行写 `本书的判断：……`（一句话，四十字内，不能来自任何一本底本）；建 `对齐表.md`，三列先填 15–25 行。写法见 `judgment-and-alignment.md`。

**5 写稿**

在 `<书名>.distill\` 下按编号写 md。章内结构、引文档位、〔综〕与未决的版式、禁写清单，见 `style-contract.md`；选哪几本、怎么对撞，见 `corpus-and-collision.md`。

**6 包引号**

```powershell
python .tools\fix_quotes.py "<书名>\<书名>.distill"
```

两个作用：把含汉字的半角 `"…"` 转成中文弯引号；把**带出处的引用块**（块内或块后有 `——《书名》`）里没包引号的原文包上“”。

第二步的边界很关键：只包带出处的块。自造例句的 blockquote 一律不动——那是作者自己的话，包上引号校验器就会当成引文去查源，一批练习题的题干会集体报"查无出处"。这条界线是踩过一次才划清的。

**7 校验**

```powershell
python "<书名>\check_book.py" "<书名>\<书名>.distill" --src ".work" --judge --syn 1
python "<书名>\check_book.py" "<书名>\<书名>.distill" --src ".work" --min 5000 --max 14000 --share 25 --judge --syn 1
```

七条规则：引文逐字回源、单本占比 ≤25%、每章至少两家对撞、题记全书 ≤3 处且只在正文章、每章字数在区间内、每章〔综〕层不少于 `--syn` 处、`--judge` 时检查判断页与对齐表。

v2.1 另有三条硬规则，默认开：**每千字 ≥2 条引文**（`--density`）、**每章 ≥6 条**（`--min-quotes`）、**每本 ≥2 条**（`--per-book`，需要 `底本.txt` 才生效）；**章长极差 <20% 报警**（提示按配额填的）。纯练习章与附录用 `--density-skip 08` 排除——习题的原料是读者自己的判断，硬塞原文会把练习写成摘录（L-04）。引文总量不足 3,000 字时，单本占比判定作废，只报提醒——分母太小，比例没有意义。

这三条是拿两卷书反测出来的：上卷 65,975 字只引了 927 字（1.4%），旧版五项检查全绿，读者仍然觉得不好看。规则见 `references/lessons.md` 的 L-01/L-02/L-03。

另有三项通俗度指标打在每行末尾：句子均长（默认上限 28 字）、六十字以上长句占比（上限 8%）、文言单字密度（上限 3/千字），超了按提醒处理，一条都别长期留着。

`--judge` 查两件：`00` 号文件里有 `本书的判断：` 这一行；`对齐表.md` 存在且正文行 ≥5。`--syn 1` 查每章至少一处 `<p class="syn">`。这两条默认关，是为了让老项目还能跑原来那五条；**新开书一律带上**，不带等于没这规矩。

报错逐条改。报"引文查无出处"的先 probe，probe 不到就换句子，不要改底本去迁就稿子。

**8 生成 HTML**

```powershell
cd "<书名>"
python build_book.py "<书名>.distill" "<书名>.html" --title "<书名>" --subtitle "<副标题>" --kicker "读本" --lead "<一句话导语>"
```

输出 `OK <书名>.html 148,241 字符 章 8 附 3`。字符数比上一版少一万以上，通常是某章没被读到，检查文件名前缀。

**9 目检**

```powershell
& "C:\Program Files\Google\Chrome\Application\chrome.exe" --headless --disable-gpu --no-sandbox --hide-scrollbars --window-size=1280,1500 --screenshot="$env:TEMP\shot.png" "file:///D:/path/to/book.html"
```

必看三处：首屏封面与目次、正文首段、某个 `#ch-3` 定位后的中间页。路径含 `&&` 或中文时，截图输出一律写 `$env:TEMP\`，写到项目目录里会失败。

**10 提交**

`.gitignore` 用白名单：放行 md / html / py / css / js / json，忽略 底本、.work、.tools、图片、大文件。commit 信息写清"几章几附录、底本哪几本"。

**10 推送**

```powershell
git ls-remote gitee
```

先确认远端仓库存在。返回 `Auth error: 404 not found!` 说明钥匙没问题、仓库没建，去网页端建空仓库再推。同级仓库命名统一 `book-<slug>`。

## 四、扩写怎么加

初稿通常只有四万字。扩写的正确姿势是脚本插入，不是手改：写一个 `expand1.py`，按 `</details>` 或某小节标题定位，往每章插一段新小节，跑完接 fix_quotes + 校验。一轮加三五千字，十轮到位。手改容易在一次 Edit 里把整段替换坏，出现过段落重复、blockquote 残留，只能用首尾标记整段重写才修得回来。

## 五、生成器的三个必查点

**容器块要整段吃掉。** `<figure class="epi">`、`<details class="ans">`、`<div class="a">` 这类块，解析时必须一路吃到闭合标签，不能遇到下一个 `<` 就停。停早了，里面的 `<figcaption>`、`<p>` 会被当正文转义，页面上直接出现 `&lt;figcaption&gt;…` 的字面文本，读者看到的就是一堆标签。

**别再包一层。** 稿件里自己写了 `<div class="a">` 的，装饰函数不能再套一个，否则 `<div class="a"><div class="a">`，答案区的左边线会画两遍。

**改完必须数一遍。** 生成后立刻统计 `&lt;` 出现次数和重复容器次数，两者都该是 0。这个检查十秒钟，比翻页找快得多。

题记的出处用 CSS 的 `figcaption::before{content:"—— "}` 加破折号，不要写进稿件——写进正文就会被当引文去查源。

## 六、Windows 坑清单

路径含 `&&`、`&`、空格时，PowerShell 必须加引号或 `-LiteralPath`；`file://` URL 里写成 `%26%26`。

不要用 heredoc 和 `export`。要跑多行 Python，先 Write 一个 .py 落盘再 `python 那个文件`，中文编码在里面声明 `# -*- coding: utf-8 -*-`。

模型落盘常把中文弯引号退化成半角 `"`，收尾必跑 fix_quotes。

Read 大文件按行读会截断，几十万字的 full_text 用 probe 或 slice，不要整读。

## 七、这套流程的边界

适合：三到五本同一主题、质量不均、需要互相校正的书。

不适合：单本（用 book-distill）、纯资料汇编（没有对撞，拼出来是剪贴簿）、需要一手档案的原创研究（底本给不了你要的材料）。判断标准只有一条：这几本书之间有没有真正的分歧。有分歧才有对撞，有对撞才有 1+1>2；全是同意的书，合成只会得到一本更长的书。