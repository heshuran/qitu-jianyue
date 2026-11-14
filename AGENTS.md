# 前端UI图标规范
1. 统一使用 Lucide 图标库，严禁混用其他图标库。
2. 严禁使用 Emoji（如 🏠、👤）或 Unicode 字符充当功能图标。
3. 严禁临时手写 `<svg>` 代码，必须通过 Lucide 组件引用（`<i data-lucide="icon-name">`）或 `icon.js` 的 `LucideIcon.svg()` 方法。
4. 图标尺寸统一：默认使用 20px 或 24px，通过 `icon-sm`(16px) / `icon-md`(20px) / `icon-lg`(24px) 类控制。
5. 图标颜色：必须使用 `currentColor` 跟随文本颜色，不硬编码颜色。
6. 线宽与视觉：默认 `strokeWidth=2`，确保整体视觉一致。
7. 引入方式：每个页面在 `<head>` 中引入 `<script src="icon.js">`，在 `</body>` 前调用 `LucideIcon.init()`。
8. 动态渲染：JS 动态插入的 DOM 包含 `<i data-lucide>` 时，需调用 `LucideIcon.refresh(rootElement)`。
