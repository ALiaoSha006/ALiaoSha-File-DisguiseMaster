# ALiaoSha-File-DisguiseMaster：文件伪装打包工具

一款把文件伪装成图片的轻量工具：选一张图片当封面，把**视频、音频、压缩包或其他任意文件**藏进去，生成的文件**看起来是图片、双击正常看图**；把它改后缀为 `.zip` 用解压软件打开，又能看到里面的文件。工具也支持反向拆解，把封面图和藏进去的文件分别导出来。

## 功能

 <p align="center">
  <img src=".Screenshot/001.png" width="600">
</p>
 <p align="center">
  <img src=".Screenshot/002.png" width="600">
</p>

- **合并伪装**：图片（封面）+ 一个或多个任意文件（ZIP（压缩文件格式）、视频、音频、图片、文档等）→ 一个图片文件，图片内容不变，后面附带 ZIP（压缩文件格式）数据。
- **保留压缩包结构**：默认把加入的 ZIP 压缩包展开到外层，打开伪装图就能直接看到压缩包里的文件；取消勾选则保留原始压缩包本身。
- **正常看图**：生成的 PNG / JPG（图片格式）可以直接用看图软件、浏览器打开。
- **当作压缩包打开**：把生成文件复制一份、后缀改成 `.zip`，用 7-Zip / WinRAR / Windows 自带解压功能都能浏览和解压出文件。
- **拆解导出**：在本工具里打开伪装图，勾选需要的文件导出，也可以单独导出封面图片。

## 注意

- 封面图片只做「尾部追加」，原始图片数据不重新压缩、不修改；支持 PNG / JPG（JPEG（联合图像专家组格式））/ BMP / GIF / WEBP 作为封面。
- 可以藏任意文件：视频（MP4 / MOV / AVI / MKV / WebM）、音频（MP3 / WAV / FLAC / OGG）、图片、文档、exe（可执行程序）等都可以；ZIP 可展开到外层，RAR / 7z / tar.gz 等会作为文件原样保存，需要对应软件打开内层压缩包。
- 视频和音频只能作为「被藏进去的内容」，不能当封面；封面目前只支持图片格式。
- 带密码的 ZIP 无法展开，会自动保留整个压缩包，不会导致合并失败。
- 生成文件会变大（原图 + 内部压缩数据）；总大小超过 4GB 暂不支持。
- 不要用图片编辑器重新保存伪装图，否则尾部的 ZIP 数据会丢失。

## 运行

**方式一：直接使用 exe（无需安装 Python）**

下载发布页的 `ALiaoSha-File-DisguiseMaster.exe` 后直接运行。

**方式二：从源码运行（需要 Python 3.10+）**

```bash
pip install -r requirements.txt
python main.py
```

## 构建 exe

```bash
pip install -r requirements.txt
python build.py
```

生成的 exe 输出到源码文件夹（同名，替换旧版）。

## 文件说明

| 文件 | 说明 |
| --- | --- |
| `main.py` | 主程序源码（界面 + 伪装/拆解逻辑） |
| `build.py` | PyInstaller（Python 打包工具）构建脚本 |
| `requirements.txt` | 依赖列表 |
| `logo.png` / `about_logo.png` / `icon.ico` | 软件图标资源 |
| `LICENSE` | 许可证（MIT） |

## 许可证（License，开源授权协议）

本项目采用 **MIT 许可证**：你可以自由使用、复制、修改、合并、发布、分发本软件，**但必须保留版权声明和许可声明**。

软件按「原样」提供，不附带任何担保（warranty，质量保证）。详情见 [LICENSE](LICENSE) 文件。

## 作者

ALiaoSha

 <p align="center">
  <img src=".Screenshot/000.png" width="400">
</p>
