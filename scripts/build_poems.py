"""Build kindle-standalone/poems.json: complete Tang and Song poems for the standby screen.

来源是 chinese-poetry 仓库（MIT）里的《唐诗三百首》《宋词三百首》。原文件是「一段一句」，
这里做了四件事：

- 繁体统一转成简体（OpenCC 按词义转，「乾坤」「宫商角徵羽」不会被错转成「干坤」「征」）；
- 去掉空白和重复收录，同一作者的同一首只留一条；
- 只收能在待机屏整首放下的诗：用 renderer 的排版逐首验算，一屏放不下的长篇不收，
  宁可不收，也不在屏上砍半首；
- 固定种子打乱顺序，唐宋混着按日期轮换。

输出是 [[题目, 作者, 正文], ...]，正文里的联、句用换行分开，文件头带来源与许可。
生成结果已提交进仓库，平时不用重建；要重建先装 `pip install opencc-python-reimplemented`。

用法：`python scripts/build_poems.py [--source 存着两个原始 JSON 的目录]`
"""
import argparse
import json
import random
import re
import sys
import tempfile
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kindle-standalone'))

import renderer as ui

SOURCE_REPO = 'https://github.com/chinese-poetry/chinese-poetry'
FILES = (
    ('tangshi.json', '全唐诗/唐诗三百首.json', '%E5%85%A8%E5%94%90%E8%AF%97/%E5%94%90%E8%AF%97%E4%B8%89%E7%99%BE%E9%A6%96.json'),
    ('songci.json', '宋词/宋词三百首.json', '%E5%AE%8B%E8%AF%8D/%E5%AE%8B%E8%AF%8D%E4%B8%89%E7%99%BE%E9%A6%96.json'),
)
# 固定种子：同一个输入永远得到同一份顺序，设备上「今天第几首」才不会因为重建而乱跳。
SEED = 20261209
# 与 renderer 里无日历版式的诗区一致：左右各留 34，最后一档整屏给诗。
POEM_WIDTH = 532
# 原文里的异体字，换成通行印本的字。第一组在扩展区，内置的思源黑体没有字形，上屏是方框；
# 第二组字体里有，但简体读者更认通行写法（「劒」→「剑」、「鴈」→「雁」）。
VARIANTS = {
    '𡒄': '壈',   # 杜甫《丹青引》：坎壈
    '𪭢': '摐',   # 高适《燕歌行》：摐金伐鼓
    '𫛸': '鶗',   # 张先《千秋岁》、蔡伸《柳梢青》：数声鶗鴂
    '𫘞': '驼',   # 杜甫《丽人行》：紫驼之峰
    '𫓩': '錝',   # 欧阳修《玉楼春》：响铮錝（另有作「铮鏦」的版本）
    '劒': '剑', '壻': '婿', '牕': '窗', '隠': '隐', '飜': '翻', '桮': '杯', '棃': '梨', '媿': '愧',
    '怳': '恍', '慙': '惭', '搥': '锤', '汚': '污', '煖': '暖', '羗': '羌', '胷': '胸', '覩': '睹', '鴈': '雁',
}
# 校勘标记：方括号括住的是整理者补正的字（「[欸]乃一声山水绿」），字留下，括号不上屏。
BRACKETS = str.maketrans('', '', '[]［］')
# 原始数据里发现的错字，按通行印本改正。
CORRECTIONS = {'青明时节': '清明时节'}
# 乐府诗集的分类名，不是题目的一部分。
YUEFU = re.compile(r'^(?:相和歌辞|杂曲歌辞|杂歌谣辞|鼓吹曲辞|横吹曲辞|清商曲辞|舞曲歌辞|琴曲歌辞|郊庙歌辞|燕射歌辞)\s+')
NOTICE = ('唐诗三百首、宋词三百首文本来自 chinese-poetry（%s），MIT 许可，'
          'Copyright (c) 2016 JackeyGao。此处转为简体、去除空白与重复，'
          '并只保留能在待机屏整首放下的篇目。' % SOURCE_REPO)
LICENSE = '''The MIT License (MIT)

Copyright (c) 2016 JackeyGao

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.'''


def fetch():
    """Download both source files into a fresh temporary directory."""
    folder = Path(tempfile.mkdtemp(prefix='kindle-poems-'))
    for name, _path, quoted in FILES:
        request = urllib.request.Request(SOURCE_REPO.replace('github.com', 'raw.githubusercontent.com') + '/master/' + quoted,
                                         headers={'User-Agent': 'kindle-desk-build'})
        with urllib.request.urlopen(request, timeout=30) as response:
            (folder / name).write_bytes(response.read(4 * 1024 * 1024))
    return folder


def load(folder):
    rows = []
    for name, path, _quoted in FILES:
        data = json.loads((folder / name).read_text(encoding='utf-8'))
        if not isinstance(data, list):
            raise ValueError('%s 不是列表' % path)
        for item in data:
            title = str(item.get('title') or item.get('rhythmic') or '').strip()
            author = str(item.get('author') or '').strip()
            lines = [''.join(str(part).split()) for part in item.get('paragraphs') or []]
            lines = [part for part in lines if part]
            if not title or not author or not lines:
                raise ValueError('%s 里有缺题目、作者或正文的条目：%r' % (path, item))
            rows.append((title, author, '\n'.join(lines)))
    return rows


def simplify(rows):
    try:
        import opencc
    except ImportError:
        raise SystemExit('缺少 OpenCC：先运行 pip install opencc-python-reimplemented')
    convert = opencc.OpenCC('t2s').convert
    fixed = str.maketrans(VARIANTS)

    def tidy(text):
        for wrong, right in CORRECTIONS.items():
            text = text.replace(wrong, right)
        return text.translate(fixed).translate(BRACKETS)

    return [(clean_title(convert(title)), convert(author), tidy(convert(text))) for title, author, text in rows]


def clean_title(title):
    """题目按通行印本整理：去掉乐府分类前缀（《相和歌辞 燕歌行》→《燕歌行》）、
    多余空白，间隔号统一成「·」（《念奴娇·赤壁怀古》那种）。"""
    title = YUEFU.sub('', title)
    return ' '.join(title.split()).replace('・', '·').strip()


def missing_glyphs(text):
    """字体里没有的字（上屏会是方框）。逐字画到小图上，和未分配码位（必然是缺字框）的点阵比。"""
    from PIL import Image, ImageDraw
    probe = Image.new('L', (48, 48), 0)
    pen = ImageDraw.Draw(probe)
    face = ui.font(20)

    def stamp(char):
        pen.rectangle((0, 0, 48, 48), fill=0)
        pen.text((4, 4), char, font=face, fill=255)
        return probe.tobytes()

    blank = stamp('\u0378')
    return sorted({char for char in text if not char.isspace() and stamp(char) == blank})


def tier_of(text):
    """这首诗落在待机屏的哪一档天气让位上，返回 (档位说明, 字号)；放不下返回 (None, None)。"""
    for kind, top, max_size, floor in ui.SOLO_TIERS:
        plan = ui.fit_complete(text, POEM_WIDTH, 736 - top - 33, max_size, floor, floor)
        if plan:
            return kind, plan[0]
    return None, None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source', help='存着 tangshi.json、songci.json 的目录；不给就临时下载')
    args = parser.parse_args()
    folder = Path(args.source) if args.source else fetch()
    original = simplify(load(folder))
    rows = []
    seen = set()
    for title, author, text in original:
        if (author, text) in seen:
            continue
        seen.add((author, text))
        rows.append((title, author, text))

    tiers = Counter()
    kept = []
    dropped = []
    for title, author, text in rows:
        kind, size = tier_of(text)
        if kind is None:
            dropped.append('%s《%s》（%d 字）' % (author, title, len(text.replace('\n', ''))))
            continue
        tiers[(kind, size)] += 1
        kept.append((title, author, text))

    blanks = missing_glyphs(''.join(title + author + text for title, author, text in kept))
    if blanks:
        raise SystemExit('内置字体缺这些字，上屏会是方框，请先在 VARIANTS 里换成通行写法：' + ''.join(blanks))
    random.Random(SEED).shuffle(kept)
    payload = dict(source=SOURCE_REPO, license=LICENSE, notice=NOTICE, count=len(kept),
                   poems=[[title, author, text] for title, author, text in kept])
    target = ROOT / 'kindle-standalone' / 'poems.json'
    target.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')), encoding='utf-8', newline='\n')

    print('原始 %d 首，去重后 %d 首，收进 %d 首；%s（%d 字节）' % (len(original), len(rows), len(kept), target.name, target.stat().st_size))
    for (kind, size), number in sorted(tiers.items(), key=lambda row: (row[0][0], row[0][1])):
        print('  %-8s %2d 号 ×%d' % (kind, size, number))
    for line in dropped:
        print('  一屏放不下，未收：' + line)
    print('  字体覆盖：全部有字形')


if __name__ == '__main__':
    main()
