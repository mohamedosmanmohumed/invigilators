(function () {
    function storedTheme() {
        try {
            return localStorage.getItem('theme');
        } catch (e) {
            return null;
        }
    }

    function systemPrefersDark() {
        return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    }

    var theme = storedTheme();
    if (theme === 'dark' || (theme !== 'light' && systemPrefersDark())) {
        document.documentElement.classList.add('dark');
    }

    window.toggleTheme = function () {
        var isDark = document.documentElement.classList.toggle('dark');
        try {
            localStorage.setItem('theme', isDark ? 'dark' : 'light');
        } catch (e) {}
    };

    document.addEventListener('DOMContentLoaded', function () {
        document.querySelectorAll('[data-theme-toggle]').forEach(function (button) {
            button.addEventListener('click', window.toggleTheme);
        });
    });
})();
