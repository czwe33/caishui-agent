// 保留不完整帧；解析失败应显式报错，不能悄悄丢失保存结果。
export function createEventParser(onEvent) {
    let buffer = ''
    const parseFrame = (frame) => {
        const payload = frame
            .split('\n')
            .filter((line) => line.startsWith('data:'))
            .map((line) => line.slice(5).trimStart())
            .join('\n')
        if (!payload || payload === '[DONE]') return
        onEvent(JSON.parse(payload))
    }
    return {
        feed(text) {
            buffer = (buffer + text).replace(/\r\n/g, '\n')
            const frames = buffer.split('\n\n')
            buffer = frames.pop()
            frames.forEach(parseFrame)
        },
        finish() {
            if (buffer.trim()) parseFrame(buffer)
            buffer = ''
        }
    }
}
