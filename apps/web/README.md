# Super SG Web

Next.js + TypeScript 前端；共享开发入口见[项目README](../../README.md)，
UI约束见[本目录AGENTS](AGENTS.md)。删除的默认Next.js教学模板不影响应用。

## 本地开发

```bash
npm ci
npm run dev
```

这是新checkout的开发命令，通常使用3000；不是重启或替换当前3300服务的指令。
当前入口、架构和运维说明见[文档索引](../../docs/README.md)。

## 配置与认证

- `NEXT_PUBLIC_API_BASE_URL` 必须对应目标API；不要混用旧测试后端。
- `NEXT_PUBLIC_SUPABASE_URL`、`NEXT_PUBLIC_SUPABASE_ANON_KEY` 是客户端公开配置。
- 所有业务调用使用当前Supabase会话；API独立校验权限。
- 不在 `NEXT_PUBLIC_*` 放管理员JWT、服务密钥、模型或路线提供商令牌。
- 管理权限由 `/api/v1/auth/session` 与服务端受控授权决定，不凭邮箱或用户可编辑metadata判断。
- `/rentals` 使用实际任务对话与保存状态；不要照早期README假设页面仍是固定mock结果。

## 验证

```bash
node --test src/lib/*.test.mjs
npm run lint
npm run build
```

不要在运行中的 `.next` 目录直接覆盖生产构建。
固定尺寸浏览器验收使用隔离context，不改变用户正在使用的窗口视口。
