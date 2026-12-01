# CDS Simbad\-数据盘点（DSH 生成 v1\.0）

**本文说明（DSH 生成，待人工复核）**

1\. 本文由 DSH 于 2026\-11\-22 直接查询 Simbad TAP 服务后整理：TAP\_SCHEMA 元数据、HD 283750 的真实返回、锥形检索、测光表查询与错误用例都来自实测。

2\. 主站 simbad\.cds\.unistra\.fr 从当前网络连不通（443 超时），实测走的是 CfA 镜像 simbad\.harvard\.edu；两站的 TAP 结构相同，但响应时间与可用性需分别评估。

3\. 文中不含任何凭据（Simbad TAP 公开、无需认证）；所有耗时为本机单次实测，含网络往返。

# 0 文档信息

|项目|填写内容|
|---|---|
|数据源名称|CDS SIMBAD 天文对象数据库（TAP 服务，ADQL 查询）|
|简称 / 测试编号前缀|SIM|
|数据形态|星表（一条记录 = 一个天体，另有标识表、测光表、文献表等）|
|数据源管理员|TODO（CDS 团队；镜像由 CfA 维护）|
|从哪里查|主站 https://simbad\.cds\.unistra\.fr/simbad/sim\-tap （本网络 443 超时）；实测镜像 https://simbad\.harvard\.edu/simbad/sim\-tap|
|数据版本 / 下载日期|无全局版本号；TAP\_SCHEMA 与数据读取于 2026\-11\-22；basic 表 22,163,492 行；核心 5 张表共 98 列、公开数据表 31 张|
|核对日期|2026\-11\-22|
|文档负责人|TODO（建议：邓翔文）|
|对应任务|CDS Simbad\-数据盘点及用例测试|
|当前状态|草案（DSH 初稿，待复核）|

# 1 一句话结论

一句话结论：Simbad 的 TAP 接口是「按名字找天体、按位置找邻居」最省事的公开源——无需认证、一条 ADQL 就能连表查标识/位置/自行/视差/测光，但它本质是文献汇编，字段常常是「某篇论文给的值」，做接入时必须同时保留来源文献（bibcode）与质量标记，否则无法解释数值差异。

|问题|回答|
|---|---|
|能回答什么问题|1）这个名字对应哪个天体（ident → basic）；2）某天区半径内有哪些已知天体（CONTAINS \+ CIRCLE）；3）该天体的位置、自行、视差、视向速度、光谱型、对象类型；4）它在各波段的星等及来源文献。|
|回答不了什么问题|1）没有光变曲线与时域序列（只有测光值，没有时间序列）；2）没有探测上限/非探测记录；3）同名多义时不会替你判断哪个是目标（如 HD 283750 与 HD 283750b 是两个天体）；4）不同文献给出的值可能互相矛盾，Simbad 只做汇总。|
|建议怎么用|需加工后用：名字解析走 ident 精确匹配 → oid 连接 basic 取位置与属性 → 位置匹配用 CONTAINS 圆查询并记录匹配半径 → 测光取 flux 表并同时保留 system（AB/Vega）与 bibcode；把「匹配到多个候选」当正常情况返回，不要只取第一条。|

# 2 数据源基本情况

|项目|情况|
|---|---|
|覆盖范围（天区 / 波段 / 时间跨度）|全天、全波段（从射电到 X 射线、γ 射线的文献值）；时间上覆盖整个文献史，但不是时域数据。|
|多久更新一次、晚多久能看到|持续更新（随新文献入库）；单条记录有 update\_date 可查。具体同步周期 TODO。|
|数据量有多大|basic 表 22,163,492 行（2026\-11\-22 实测 COUNT）；公开数据表 31 张（另有 5 张 TAP\_SCHEMA 表）；核心 5 张表（basic/ident/ids/flux/allfluxes）共 98 列。|
|能不能转发、引用时要不要致谢|TODO（CDS 通常要求引用 Simbad 相关论文与致谢，具体措辞需查官网）。|
|稳定不稳定|主站从本网络不可达（443 超时）；CfA 镜像可用，单次查询 1–6 秒。长期稳定性未测。|
|存档修订策略（旧数据会不会被清掉、发过的内容会不会被改）|记录会被新文献修订（update\_date 变化），旧值通常被覆盖而不是并存；历史版本不在 TAP 里，要留证据必须自己存 bibcode \+ 抓取时间。|
|有没有别人整理好的版本|有镜像（如 simbad\.harvard\.edu）；部分聚合服务（VizieR、astroquery）只是客户端封装，不是另一份数据。|

# 3 怎么查数据

## 3\.1 查询方式

TAP（Table Access Protocol）\+ ADQL，同步端点 /simbad/sim\-tap/sync：GET/POST 传 REQUEST=doQuery、LANG=ADQL、FORMAT=json\|votable、QUERY=\.\.\.。也可用 astroquery\.simbad 或 pyvo 封装。另有网页版 sim\-id / sim\-coo，不适合自动化。

## 3\.2 登录与限流

|项目|说明|
|---|---|
|要不要登录|不要，TAP 公开。|
|限流额度（每分钟、每天最多查几次）|TODO（未在响应头或文档中看到明确配额；同步端点有服务端超时，实测最长一次 COUNT 用了 5\.8 秒）。|
|一次最多返回多少条|由 MAXREC 控制；不传时服务端有默认上限（未测）。实测 MAXREC=3 时只返回 3 行，且 JSON 里没有溢出标记。|
|一次查询等多久算超时|实测 0\.7–5\.8 秒；建议客户端超时设 60 秒以上，大表 COUNT 会更久。|
|失败了要不要重试|建议对 5xx/超时重试；400 是查询语法错误，重试无意义。|

## 3\.3 查询条件

本质是 ADQL：没有固定参数，只有 SQL 式条件。最常用的三种写法：

|条件|必填|单位|说明|示例|
|---|---|---|---|---|
|按名字（ident\.id）|—|—|JOIN basic ON oid = ident\.oidref，精确匹配（大小写与空格敏感）|i\.id = 'HD 283750'|
|按位置（CONTAINS）|—|度|圆查询，中心与半径都用度|CONTAINS\(POINT\('ICRS', ra, dec\), CIRCLE\('ICRS', 69\.226, 27\.135, 0\.0833\)\) = 1|
|按类型（otype）|—|—|对象类型代码，需查 otypedef 表|otype = 'BY\*'|
|MAXREC|否|条|限制返回行数（服务端截断，不报错）|MAXREC=100|

## 3\.4 返回什么、出错长什么样

FORMAT=json 时返回 \{"metadata": \[\.\.\.\], "data": \[\[\.\.\.\], \.\.\.\]\}，metadata 给出每列的 name/datatype/unit/ucd；没有数据时 data 是空数组。

|情况|会看到什么|怎么处理|
|---|---|---|
|查询语法错 / 字段名错|HTTP 400，且返回体是 VOTable XML（即使请求了 FORMAT=json），INFO 里写 QUERY\_STATUS=ERROR 与原因|要同时能解析 JSON 与 VOTable；400 不要重试|
|查不到结果|HTTP 200，data 为 \[\]|按「无匹配」处理|
|结果超过 MAXREC|HTTP 200，静默截断，JSON 无溢出标记|返回值条数等于上限时，必须用 COUNT\(\*\) 复核|
|主站不可达|TCP 连接超时（本网络实测）|换镜像或走代理；把主机写进配置，不要硬编码|
|服务端超时 / 5xx|HTTP 5xx 或连接中断|缩小查询（加 WHERE / TOP / MAXREC）后重试|

## 3\.5 一个能跑的例子

```python
import requests

TAP = "https://simbad.harvard.edu/simbad/sim-tap/sync"
QUERY = """
SELECT b.main_id, b.oid, b.ra, b.dec, b.otype_txt, b.pmra, b.pmdec,
       b.plx_value, b.sp_type, b.nbref
FROM basic AS b
JOIN ident AS i ON b.oid = i.oidref
WHERE i.id = 'HD 283750'
"""
resp = requests.get(
    TAP,
    params={"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "json", "QUERY": QUERY},
    timeout=60,
)
resp.raise_for_status()
payload = resp.json()
print(payload["data"])

```

## 3\.6 现成的工具和脚本

客户端可用 astroquery\.simbad（封装了 sim\-id/sim\-script）或 pyvo（通用 TAP）；本项目尚无自建封装。astroquery 的默认地址指向主站，本网络下需要手动改到镜像。

# 4 字段清单

收录实际接入会用到的 3 张表：**basic**（67 列，对象主表）、**ident**（2 列，标识符表）、**flux**（9 列，测光表），共 **78 列**。另有 ids、allfluxes、has\_ref、ref、mesXxx 等其余 26 张表未逐列展开——它们的列可按需查 TAP\_SCHEMA\.columns，展开全部会淹没主线。「是否采用」统一写「待定」，等第 6 章的数据结构定下来再填。

## 4\.1 标识与元数据

|字段名|类型|单位|含义|取值/示例|能不能空|是否采用|备注|
|---|---|---|---|---|---|---|---|
|basic\.main\_id|文本|—|主标识（人类可读名）|HD 283750|不能|待定|唯一；人类可读，但不要当连接键|
|basic\.oid|整数|—|对象内部 ID（跨表连接键）|717335|不能|待定|22,163,492 行 basic 的主键；与 ident\.oidref / flux\.oidref 连接|
|basic\.otype|文本|—|对象类型代码（如 BY\*、WD\*、Rad）|BY\*|不能|待定|代码，需查 otypedef 表取中文/英文定义|
|basic\.otype\_txt|文本|—|对象类型说明|BY\*|可以|待定||
|basic\.nbref|整数|—|关联文献数|295|可以|待定||
|basic\.update\_date|文本|—|记录最后更新日期|2026\-10\-01|可以|待定|格式 YYYY\-MM\-DD；可当版本线索|
|ident\.id|文本|—|标识符（一个对象可有多个）|HD 283750|不能|待定|大小写与空格敏感；同名多义要小心|
|ident\.oidref|整数|—|指向 basic\.oid 的外键|717335|不能|待定|与 basic\.oid 连接|

## 4\.2 位置

|字段名|类型|单位|含义|取值/示例|能不能空|是否采用|备注|
|---|---|---|---|---|---|---|---|
|basic\.ra|小数|deg|赤经（ICRS，J2000）|69\.201009|不能|待定|ICRS/J2000；与 EP 候选体的 ra 同框架|
|basic\.ra\_prec|整数|—|赤经精度（小数位数）|14|可以|待定||
|basic\.dec|小数|deg|赤纬（ICRS，J2000）|27\.132191|不能|待定|ICRS/J2000|
|basic\.dec\_prec|整数|—|赤纬精度（小数位数）|14|可以|待定||
|basic\.coo\_err\_maj|小数|mas|坐标误差长轴|0\.0429|可以|待定|单位 mas，不是角分/角秒|
|basic\.coo\_err\_maj\_prec|整数|—|精度（小数位数）|4|可以|待定||
|basic\.coo\_err\_min|小数|mas|坐标误差短轴|0\.0266|可以|待定||
|basic\.coo\_err\_min\_prec|整数|—|精度（小数位数）|4|可以|待定||
|basic\.coo\_err\_angle|整数|deg|误差椭圆位置角|90|可以|待定||
|basic\.coo\_qual|字符|—|坐标质量标记|A|可以|待定|A/B/C… 含义需查文档|
|basic\.coo\_wavelength|字符|—|坐标来源波段|O|可以|待定||
|basic\.coo\_bibcode|字符|—|引用文献代码|2020yCat\.1350\.\.\.\.0G|可以|待定||
|basic\.hpx|整数|—|Healpix 编号（ORDER=10）|275849|可以|待定|可用于按天区粗筛|

## 4\.3 自行

|字段名|类型|单位|含义|取值/示例|能不能空|是否采用|备注|
|---|---|---|---|---|---|---|---|
|basic\.pmra|小数|mas\.yr\-1|赤经方向自行|232\.17|可以|待定|已含 cos\(dec\) 因子，可直接与自行合成|
|basic\.pmra\_prec|整数|—|精度（小数位数）|3|可以|待定||
|basic\.pmdec|小数|mas\.yr\-1|赤纬方向自行|\-147\.481|可以|待定||
|basic\.pmdec\_prec|整数|—|精度（小数位数）|3|可以|待定||
|basic\.pm\_err\_maj|小数|mas\.yr\-1|自行误差（轴/角）|0\.062|可以|待定||
|basic\.pm\_err\_maj\_prec|整数|—|精度（小数位数）|3|可以|待定||
|basic\.pm\_err\_min|小数|mas\.yr\-1|自行误差（轴/角）|0\.042|可以|待定||
|basic\.pm\_err\_min\_prec|整数|—|精度（小数位数）|3|可以|待定||
|basic\.pm\_err\_angle|整数|deg|自行误差（轴/角）|90|可以|待定||
|basic\.pm\_qual|字符|—|质量标记|A|可以|待定||
|basic\.pm\_bibcode|字符|—|引用文献代码|2020yCat\.1350\.\.\.\.0G|可以|待定||

## 4\.4 视差

|字段名|类型|单位|含义|取值/示例|能不能空|是否采用|备注|
|---|---|---|---|---|---|---|---|
|basic\.plx\_value|小数|mas|视差|57\.4873|可以|待定|单位 mas；倒数为距离（pc）|
|basic\.plx\_prec|整数|—|精度（小数位数）|4|可以|待定||
|basic\.plx\_err|小数|mas|视差误差|0\.0471|可以|待定||
|basic\.plx\_qual|字符|—|质量标记|A|可以|待定||
|basic\.plx\_err\_prec|整数|—|精度（小数位数）|4|可以|待定||
|basic\.plx\_bibcode|字符|—|引用文献代码|2020yCat\.1350\.\.\.\.0G|可以|待定||

## 4\.5 视向速度与红移

|字段名|类型|单位|含义|取值/示例|能不能空|是否采用|备注|
|---|---|---|---|---|---|---|---|
|basic\.rvz\_type|字符|—|视向速度/红移相关|v|可以|待定||
|basic\.rvz\_radvel|小数|km\.s\-1|视向速度|35\.51|可以|待定|单位 km/s，正值远离|
|basic\.rvz\_radvel\_prec|整数|—|精度（小数位数）|2|可以|待定||
|basic\.rvz\_redshift|小数|—|红移|0\.000118456|可以|待定||
|basic\.rvz\_redshift\_prec|整数|—|精度（小数位数）|（空）|可以|待定||
|basic\.rvz\_err|小数|km\.s\-1|视向速度 / 红移误差|0\.04|可以|待定||
|basic\.rvz\_err\_prec|整数|—|精度（小数位数）|2|可以|待定||
|basic\.rvz\_nature|字符|—|视向速度/红移相关|s|可以|待定||
|basic\.rvz\_qual|字符|—|质量标记|A|可以|待定||
|basic\.rvz\_bibcode|字符|—|引用文献代码|2018A\&A\.\.\.619A\.\.81H|可以|待定||
|basic\.rvz\_wavelength|字符|—|视向速度/红移相关|O|可以|待定||
|basic\.vlsr|小数|km\.s\-1|相对 LSR 的速度|（空）|可以|待定||
|basic\.vlsr\_err|小数|km\.s\-1|LSR 速度相关|（空）|可以|待定||
|basic\.vlsr\_wavelength|字符|—|LSR 速度相关|（空）|可以|待定||
|basic\.vlsr\_bibcode|字符|—|引用文献代码|（空）|可以|待定||
|basic\.vlsr\_min|小数|km\.s\-1|LSR 速度相关|（空）|可以|待定||
|basic\.vlsr\_max|小数|km\.s\-1|LSR 速度相关|（空）|可以|待定||

## 4\.6 光谱、形态与尺寸

|字段名|类型|单位|含义|取值/示例|能不能空|是否采用|备注|
|---|---|---|---|---|---|---|---|
|basic\.sp\_type|文本|—|MK 光谱型|K2\.5Ve|可以|待定|字符串，含 luminosity class|
|basic\.sp\_qual|字符|—|质量标记|C|可以|待定||
|basic\.sp\_bibcode|字符|—|引用文献代码|1989ApJS\.\.\.71\.\.245K|可以|待定||
|basic\.morph\_type|文本|—|形态类型|（空）|可以|待定||
|basic\.morph\_qual|字符|—|质量标记|（空）|可以|待定||
|basic\.morph\_bibcode|字符|—|引用文献代码|（空）|可以|待定||
|basic\.galdim\_majaxis|小数|arcmin|角尺寸长轴|（空）|可以|待定|单位角分|
|basic\.galdim\_majaxis\_prec|整数|—|精度（小数位数）|（空）|可以|待定||
|basic\.galdim\_minaxis|小数|arcmin|角尺寸短轴|（空）|可以|待定||
|basic\.galdim\_minaxis\_prec|整数|—|精度（小数位数）|（空）|可以|待定||
|basic\.galdim\_angle|整数|deg|星系椭圆位置角|（空）|可以|待定||
|basic\.galdim\_qual|字符|—|质量标记|（空）|可以|待定||
|basic\.galdim\_wavelength|字符|—|星系尺寸相关|（空）|可以|待定||
|basic\.galdim\_bibcode|字符|—|引用文献代码|（空）|可以|待定||

## 4\.7 测光（flux 表）

|字段名|类型|单位|含义|取值/示例|能不能空|是否采用|备注|
|---|---|---|---|---|---|---|---|
|flux\.oidref|整数|—|指向 basic\.oid 的外键|（空）|不能|待定|与 basic\.oid 连接|
|flux\.filter|文本|—|滤光片 / 波段名|V|可以|待定|如 U/B/V/J/H/K/G/R/I 等|
|flux\.flux|小数|—|星等值|8\.1|可以|待定|星等，不是流量；数值越大越暗|
|flux\.flux\_err|小数|—|星等误差|0\.01|可以|待定||
|flux\.flux\_err\_prec|整数|—|精度（小数位数）|（空）|可以|待定||
|flux\.flux\_prec|整数|—|精度（小数位数）|（空）|可以|待定||
|flux\.system|字符|—|测光系统（A=AB，V=Vega）|V|可以|待定|同一条记录里可能混用 AB 与 Vega，必须看这列|
|flux\.qual|字符|—|测光质量标记|D|可以|待定|D/C/E 等标记，含义需查 filter/文档|
|flux\.bibcode|字符|—|测光来源文献|（空）|可以|待定||

## 4\.8 数量小结

字段总数：78（basic 67 \+ ident 2 \+ flux 9）。分组数量：标识与元数据 8、位置 13、自行 11、视差 6、视向速度与红移 17、光谱形态与尺寸 14、测光 9。

另有 3 张常用表未展开：**ids**（全部别名拼成一个字符串，适合模糊搜索，不适合做连接）、**allfluxes**（18 个宽列星等，一次取全波段方便）、**has\_ref**/**ref**（文献关联，做溯源时用）。

最重要的字段（不超过 5 个）：basic\.oid（跨表连接键）、basic\.ra/dec（位置匹配）、basic\.otype（对象类型，决定要不要跟）、flux\.filter/flux/system（测光口径）、basic\.update\_date（版本线索）。

# 5 含义与容易出错的地方

|要核对的事|这个源的情况|状态|
|---|---|---|
|坐标是哪种（ICRS 还是 J2000）、有没有做自行改正|ra/dec 为 ICRS、J2000 历元（TAP 元数据的 utype 明确写着）；坐标不是自行改正后的位置。|已核对|
|时间用哪个时区、是年月日还是 MJD、精确到秒还是天|几乎没有观测时间字段；只有 update\_date（YYYY\-MM\-DD）表示记录更新日期。时域分析不要指望它。|已核对|
|亮度是 Vega 还是 AB、哪个滤光片|flux 表同时有 filter（波段）与 system（A=AB，V=Vega）；同一对象不同波段可能来自不同系统，必须逐行看。|已核对|
|误差是 1σ 还是 90%、是圆还是椭圆|坐标误差用椭圆三参数（coo\_err\_maj/min/angle，单位 mas）；测光误差是 flux\_err，未声明置信度。|部分已核对（置信度待确认）|
|没测到时怎么写（上限、空白、还是填 99）|缺就是 null（JSON 里是 null），不是 99 或 0；同一对象的可选列大多为空。|已核对|
|同一条记录怎么认、修订后编号变不变|用 oid（内部 ID，稳定）；main\_id 是人类可读名，可在改名后变化；update\_date 反映最近修订。|已核对|
|能不能用名字查、一个名字对应多个天体怎么办|能，ident\.id 精确匹配；但同名/近似名是不同天体（实测 HD 283750 与其 b、B 分量是三条记录），星表还会返回行星、白矮星、射电源等邻居。|已核对|
|查不到 / 超时 / 查太频繁时，分别返回什么|查不到：200 \+ 空数组；语法错：400 \+ VOTable 错误；主站不可达：TCP 超时；限流未实测。|部分已核对|
|单位是否统一（度还是角秒、流量用什么单位）|位置与圆查询用度；坐标误差与自行、视差用 mas（毫角秒）；自行单位 mas/yr；视向速度 km/s；角尺寸 arcmin；测光是星等（无量纲）。|已核对|

## 5\.1 需要找人确认的问题

1. 主站 simbad\.cds\.unistra\.fr 在本网络 443 超时，是网络策略还是临时故障？长期接入要不要固定用镜像？

2. TAP 的默认 MAXREC 与超时时间是多少？大批量匹配时如何分批？

3. CDS 的引用与致谢要求的确切措辞（论文里怎么写）？

4. 坐标误差椭圆的置信度（1σ 还是 90%）在文档里有没有明确说明？

5. 同一对象在不同文献里数值冲突时，Simbad 的取值优先级是什么？

# 6 和我们自己的数据结构怎么对应

TODO：我们自己的数据结构（内部模型）还没定，这一章先空着。等它定下来，再把每个来源字段填进下表；「是否采用」那一列也在那时统一判定。目前可以确定两条：跨表连接一律用 oid（不是 main\_id）；测光值必须连 system 与 filter 一起保存，否则无法换算。

|我们的字段|来源字段|怎么换算|缺了怎么办|状态|
|---|---|---|---|---|
|TODO|TODO|TODO（换单位、换时区、换说法）|TODO|待填|
|TODO|TODO|TODO|TODO|待填|
|TODO|TODO|TODO|TODO|待填|

两边对不上时听谁的：TODO（多个源不一致时的优先级和依据）。

# 7 实际调用测试

说明：下列结果全部为 2026\-11\-22 实测（CfA 镜像），耗时是 curl 的 time\_total（含网络往返），不含客户端启动。编号前缀 SIM。

|ID|测什么|怎么测（输入）|应该看到什么|实际看到什么|耗时|结论|脚本|
|---|---|---|---|---|---|---|---|
|SIM\-01|按名字精确查询|ident\.id = 'HD 283750'，JOIN basic 取位置/自行/视差/光谱型|返回且仅返回 1 条，字段与预期一致|1 条：oid 717335、ra 69\.2010°、dec 27\.1322°、otype BY\*、pmra 232\.17、pmdec −147\.481、plx 57\.4873、sp\_type K2\.5Ve、nbref 295|5\.2 秒|通过|q1|
|SIM\-02|锥形检索（含边界与多义）|CIRCLE\('ICRS', 69\.226, 27\.135, 0\.0833\)（半径 5 角分）|返回若干条，且都在 5 角分内|COUNT = 8；TOP 10 取回 8 条，含 HD 283750、HD 283750B、HD 283750b、两颗 Gaia 白矮星、NVSS 射电源等——同名/邻近天体混在一起|1\.6 秒（COUNT）/ 4\.8 秒（取行）|通过|q2、q3|
|SIM\-03|测光表查询|flux\.oidref = 717335|返回该对象的各波段星等|7 行：V=8\.10、B=9\.19、J=5\.945、H=5\.40、K=5\.24、R=7\.40、G=7\.7457；system 均为 V（Vega），qual 有 D/C/E 三种|1\.1 秒|通过|q4|
|SIM\-04|出错行为|SELECT nonexistent\_col FROM basic|明确报错且能定位原因|HTTP 400，返回体是 VOTable XML（不是 JSON），INFO 写 QUERY\_STATUS=ERROR，原因「1 unresolved identifiers: nonexistent\_col」|0\.7 秒|通过（格式不一致，需兼容）|q5|
|SIM\-05|结果上限与截断|SELECT TOP 1000 main\_id FROM basic，MAXREC=3|最多 3 行，并能知道被截断|返回 3 行；JSON 里没有 overflow / 截断标记，只能靠「条数等于上限」推断|1\.3 秒|通过（需自行检测截断）|q6|

## 7\.1 异常现象记录

- 主站 simbad\.cds\.unistra\.fr 从本网络 443 连接超时（15 秒无响应），镜像 simbad\.harvard\.edu 正常——接入必须把主机做成可配置项，并准备回退。

- FORMAT=json 只在成功时生效：查询语法错误时返回 VOTable XML，HTTP 400。客户端必须按 Content\-Type 分支解析。

- MAXREC 截断是静默的：JSON 没有溢出标记。返回值条数等于上限时不可信，必须 COUNT 复核。

- 「HD 283750」附近 5 角分内就有 8 个天体，其中 HD 283750B 与 HD 283750b 分别是白矮星伴星与行星候选——名字相近但 oid 完全不同，按名字模糊匹配会出错。

- 同一对象的测光值 system 全部为 V（Vega），但若换对象可能出现 A（AB）；system 列必须随星等一起保存。

- basic 有 67 列，但单条记录里大量 \*\_prec/\*\_qual/\*\_bibcode 为空；不要假设「列存在 = 值存在」。

## 7\.2 定期重访检查

建议：每周对固定目标（如 HD 283750，oid 717335）重跑 SIM\-01～SIM\-03，逐字段比对位置、自行、视差与星等；同时记录 basic 的 COUNT\(\*\) 与 update\_date 变化，用于发现「数据被修订」与「库在增长」。查询句柄（ADQL 字符串）和期望值一起存进仓库，比对脚本只比关键字段，不做整行哈希。

# 8 附录

## 8\.1 原始返回样例

```json
{
  "metadata": [
    {"name": "main_id", "datatype": "CHAR", "ucd": "meta.id;meta.main"},
    {"name": "oid", "datatype": "BIGINT"},
    {"name": "ra", "datatype": "DOUBLE", "unit": "deg", "ucd": "pos.eq.ra;meta.main"}
  ],
  "data": [
    ["HD 283750", 717335, 69.20100895942, 27.132191170700004, "BY*",
     232.17, -147.481, 57.4873, "K2.5Ve", 295]
  ]
}
```

## 8\.2 脚本和数据

本次实测的原始响应保存在 03协作说明/simbad/：tables\.json、columns\.json、q1～q9。查询脚本就是普通的 requests 调用（见 3\.5），没有私有依赖。

```python
import requests

TAP = "https://simbad.harvard.edu/simbad/sim-tap/sync"

def tap(query, maxrec=None):
    params = {"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "json", "QUERY": query}
    if maxrec:
        params["MAXREC"] = maxrec
    resp = requests.get(TAP, params=params, timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(f"TAP error {resp.status_code}: {resp.text[:200]}")
    return resp.json()

# 1) 5 角分内的已知天体
cone = """
SELECT main_id, ra, dec, otype_txt
FROM basic
WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', 69.226, 27.135, 0.0833)) = 1
"""
for row in tap(cone)["data"]:
    print(row)

# 2) 某对象的各波段星等（注意 system 列）
flux = """
SELECT filter, flux, flux_err, system, qual
FROM flux WHERE oidref = 717335
"""
for row in tap(flux)["data"]:
    print(row)
```

## 8\.3 修改记录

|日期|版本|修改人|改了什么|
|---|---|---|---|
|2026\-11\-22|v1\.0|DSH（DeepSeek Harness）|首次成稿：实测 TAP 元数据（36 表 / 98 列 / 22,163,492 行）、名字查询、锥形检索、测光、错误与截断行为；第 6 章按模板约定留 TODO|

