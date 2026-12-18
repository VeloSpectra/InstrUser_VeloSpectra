# Third-party software and notices for InstrUser_VeloSpectra 1.4.2

Bilingual release dated December 17, 2026.

The original program is released under GNU GPL version 3 only. See LICENSE for the complete terms. Programs, models, runtimes, icons and instrument interfaces remain subject to their respective owners' rights and licenses. The licenses directory in the distribution records component versions, sources and the copyright and license files collected from installed packages. Upstream notices may cover optional components absent from this build.

## Editor and desktop window

- Drawflow JavaScript and CSS by Jero Soler, Copyright (c) 2020 Jero Soler, MIT. See frontend/lib/Drawflow-LICENSE.txt or licenses/Drawflow/LICENSE.txt. https://github.com/jerosoler/Drawflow
- pywebview uses BSD 3-Clause. Microsoft terms apply separately to the Microsoft Edge WebView2 SDK, loader and runtime. The host Windows environment supplies WebView2 Runtime. Use --no-browser to start the local service and connect manually with a system browser. SDK license at https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3856.49/License
- Python.NET, clr-loader and pywin32 retain their respective notices. Microsoft redistribution terms apply to Visual C++ runtimes. https://learn.microsoft.com/cpp/windows/redistributing-visual-cpp-files
- The proxy_tools 0.1.0 package metadata states MIT. Its source header identifies a BSD origin in Werkzeug, (c) 2013 Armin Ronacher, adapted by Jonathan Tushman in 2014. Both statements are retained. Check upstream permissions before redistribution. https://pypi.org/project/proxy-tools/

## Recognition and computation

- OpenCV and opencv-python-headless wrapper code retain their notices in licenses/opencv-python-headless. Development wheels may include an LGPL FFmpeg video plugin. This Windows build excludes opencv_videoio_ffmpeg*.dll and retains the original notices. Review files separately for earlier or repackaged builds. https://github.com/opencv/opencv-python
- RapidOCR and the bundled PaddleOCR models use their respective Apache-2.0 terms. See MODEL_LICENSES.md for detection, classification and recognition model sources and rights. ONNX Runtime's MIT license and third-party notices are included separately. https://github.com/RapidAI/RapidOCR and https://github.com/microsoft/onnxruntime
- Shapely uses BSD terms. Its bundled GEOS library uses the LGPL. See LICENSE_GEOS and https://download.osgeo.org/geos/ for upstream source. Do not impede users' ability to replace libraries or debug modifications under the applicable licenses. FlatBuffers uses Apache-2.0 at https://github.com/google/flatbuffers . NumPy, Pillow, pyclipper and other components retain upstream licenses.
- The Python interpreter is provided under PSF and related terms. See the components list for FastAPI, Starlette, Uvicorn, Pydantic, MSS, psutil and other dependencies. The PyInstaller bootloader uses its GPL exception at https://pyinstaller.org/en/stable/license.html . Installer builds using Inno Setup are also subject to that build tool's license.

## Distribution

User-created projects, data and screenshots do not automatically become GPL-licensed through use of this program. Do not publish restricted third-party content, accounts or actual instrument data without authorization. No instrument manufacturer trademark or software redistribution rights are granted.

The source folder contains project source code and build scripts. Distributors must check license compatibility, binary redistribution permissions, corresponding source delivery and other obligations for the versions actually shipped. Upstream links provide provenance and cannot replace required materials. This list does not certify compliance for all dependencies.
