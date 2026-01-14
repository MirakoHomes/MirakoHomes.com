(function ($) {
    "use strict";

    const $layout_type = $("body");
    const $setting_check = $(".setting-check");

    // Apply saved mode on load.
    if (localStorage.getItem("darkMode") === "true") {
        $layout_type.addClass("dark-layout");
        $setting_check.prop("checked", true);
    }

    // Handle light-dark mode toggle.
    $setting_check.on("click", function () {
        const isDarkMode = this.checked;
        localStorage.setItem("darkMode", isDarkMode);
        $layout_type.toggleClass("dark-layout", isDarkMode);

        // Update CKEditor theme if editor is ready.
        if (window.editor) {
            updateEditorTheme();
        }
    });

    $(".customizer-links").on("click", function () {
        $(".customizer-wrap").addClass("open");
        $(".left-sidebar").css("left", "-365px");
        $(".left-sidebar").removeClass("open");
    });

    $(".setting-back").on("click", function () {
        $(".customizer-wrap").removeClass("open");
    });
})(jQuery);