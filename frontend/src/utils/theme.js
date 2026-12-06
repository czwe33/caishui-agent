const THEME_KEY = 'yunzhangfang-theme'

export const themeOptions = [
    { value: 'quiet', label: '克制白灰' },
    { value: 'pine', label: '雾松绿' },
    { value: 'teal', label: '青绿' }
]

export function getTheme() {
    const saved = localStorage.getItem(THEME_KEY)
    return themeOptions.find((option) => option.value === saved)?.value ?? themeOptions[0].value
}

export function setTheme(theme) {
    if (!themeOptions.some((option) => option.value === theme)) return
    document.documentElement.dataset.theme = theme
    localStorage.setItem(THEME_KEY, theme)
}
