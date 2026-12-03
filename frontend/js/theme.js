const allowedAccents = new Set(["blue", "green", "purple"]);
const storedAccent = localStorage.getItem("methanevision-theme-accent") || "blue";

document.documentElement.dataset.accent = allowedAccents.has(storedAccent) ? storedAccent : "blue";

const sidebar = document.querySelector(".sidebar");
const sidebarCollapseKey = "methanevision-sidebar-collapsed";

if (sidebar) {
    if (!sidebar.id) sidebar.id = "primarySidebar";

    const collapseButton = document.createElement("button");
    collapseButton.className = "sidebar-collapse-toggle";
    collapseButton.type = "button";
    collapseButton.setAttribute("aria-controls", sidebar.id);
    collapseButton.innerHTML = '<i class="fa-solid fa-chevron-left" aria-hidden="true"></i>';
    document.body.appendChild(collapseButton);

    document.documentElement.style.setProperty(
        "--sidebar-expanded-width",
        getComputedStyle(sidebar).width
    );

    const desktopLayout = window.matchMedia("(min-width: 901px)");
    let expandedSidebarWidth = getComputedStyle(sidebar).width;
    const updateSidebarState = () => {
        if (!document.body.classList.contains("sidebar-collapsed")) {
            expandedSidebarWidth = getComputedStyle(sidebar).width;
            document.documentElement.style.setProperty(
                "--sidebar-expanded-width",
                expandedSidebarWidth
            );
        }

        const collapsed = desktopLayout.matches
            && localStorage.getItem(sidebarCollapseKey) === "true";
        document.body.classList.toggle("sidebar-collapsed", collapsed);
        collapseButton.setAttribute("aria-expanded", String(!collapsed));
        collapseButton.setAttribute(
            "aria-label",
            collapsed ? "Expand navigation" : "Collapse navigation"
        );
        collapseButton.title = collapsed ? "Expand navigation" : "Collapse navigation";

        sidebar.querySelectorAll(".sidebar-nav .nav-item").forEach((item) => {
            const label = item.querySelector("span:not(.nav-badge)")?.textContent.trim();
            if (!label) return;
            item.setAttribute("aria-label", label);
            if (collapsed) item.title = label;
            else item.removeAttribute("title");
        });
    };

    collapseButton.addEventListener("click", () => {
        const collapsed = !document.body.classList.contains("sidebar-collapsed");
        localStorage.setItem(sidebarCollapseKey, String(collapsed));
        updateSidebarState();
    });

    if (desktopLayout.addEventListener) {
        desktopLayout.addEventListener("change", updateSidebarState);
    } else {
        desktopLayout.addListener(updateSidebarState);
    }

    updateSidebarState();
}