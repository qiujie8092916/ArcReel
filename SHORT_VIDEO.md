# Short video studio / 短视频创作

Modified distribution, 2026-12-17. Powered by ArcReel — https://github.com/ArcReel/ArcReel

## 中文

基于参考生视频项目的短视频编辑功能。进入项目后从顶栏打开「短视频」。在同一项目管理镜头、角色、素材和时间线。会话使用项目原有的 Agent 设置。短视频编辑页当前为中文。

1. 打开带分集和脚本的参考生视频工程。选择已有单元或新镜头，核对人物、衍生图与独立声线。选择「不使用角色」可以纯文字创作。新镜头保存后成为原项目的视频单元。
2. 可选导入商品或造型图片。来源地址只记录出处，不自动访问网站。要让模型使用图片，在镜头指令中按核对页的实际顺序引用。切换创作类型可插入场景提纲。
3. 参考跟拍可将带声音的视频转换成 24 fps 动作片，查看 40 ms 窗内的低频峰值。峰值只供定位，请试听并校正。标记单独存档，模型实际收到的动作说明以镜头指令为准。原声锁定使用同一动作文件的音轨，不能与独立声线共用。
4. 检查本机服务，核对实际提示、帧数、种子与素材后再提交。队列排队时可以取消。运行中只保证请求停止接收，远端可能仍在计算。渲染进度来自服务端。计费页面无报价时显示未定价。
5. 生成结果保留为候选，先对照原声、身份和连续性，再导出并采用。核对原始镜头正文，避免把旧片错配到新稿。采用会调用项目原生上传流程，保留缩略图和版本。多镜剪辑、配乐和字幕使用原生时间线。
6. 项目 source/shorts 目录包含草稿、输入、输出和渲染记录，导出或共享工程时应一并检查这些文件。不要将真实项目、凭据、模型或运行日志提交到代码仓库。

## Configuration / 服务配置

Set SHORT_VIDEO_ENGINES on the server as a JSON object and restart the application. Each key identifies one administratively configured local service. The browser cannot supply arbitrary destinations. In Docker Desktop use host.docker.internal for a service on the host. For native installations use 127.0.0.1. No model files or external services are installed by this feature.

```json
{
  "local": {"label":"Local video","adapter":"tela","url":"http://127.0.0.1:8765"},
  "text": {"label":"Text video","adapter":"text-video-json","model":"example","url":"http://127.0.0.1:8766"}
}
```

Both adapters use POST /v1/videos, poll GET /v1/videos/{id}, and read MP4 bytes from /content under the same job. The optional status check uses GET /v1/models. The tela adapter accepts ordered images, video, and audio data URIs. The text-video-json adapter sends prompt, size, seconds, seed and an optional model, rejecting reference inputs and sound. It is an example contract for compatible services. The UI uses a 24 fps and 8n+1 frame grid. Other frame grids, job lifecycles or sampling protocols require a new adapter. Existing ArcReel providers and agent runtimes remain available on their original project pages.

## English workflow

Open a reference-video project with an episode script. Choose Short videos in the project header. Select a shot or create one, choose optional references, and write a prompt. Review the request before submitting it. Rendering uses the existing queue and usage ledger. A candidate never replaces the current clip until explicitly adopted through the original upload and versioning flow. Compare the source and candidate at normal speed, step through motion, and verify the soundtrack. Use the project timeline to combine multiple shots. Source links are annotations only. Beat candidates need manual review. A stop request may discard a result without halting GPU computation.

## Validation

Run the project's documented gate and the focused tests in tests/unit/test_short_video.py. Use an isolated project and authenticated session for browser verification. Check that the production project remains unchanged until the new deployment is accepted. See LICENSE and NOTICE for upstream licensing and attribution.
