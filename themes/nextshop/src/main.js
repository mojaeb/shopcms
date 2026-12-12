import {
  createElement,
  // Navigation / UI
  Menu,
  X,
  Search,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ArrowLeft,
  ArrowRight,
  // Shopping
  ShoppingCart,
  ShoppingBag,
  Heart,
  Package,
  // User / Account
  User,
  LogIn,
  LogOut,
  LayoutDashboard,
  LayoutGrid,
  // Commerce
  Truck,
  ShieldCheck,
  BadgeCheck,
  Headphones,
  CreditCard,
  Receipt,
  TicketPercent,
  RotateCcw,
  Lock,
  // Content
  FileText,
  MessageSquare,
  Phone,
  Smartphone,
  Mail,
  MessageCircle,
  Clock,
  HelpCircle,
  Info,
  // Actions / Misc
  Minus,
  Plus,
  ImageOff,
  Layers,
  MapPin,
  MapPinned,
  Pencil,
  Check,
  CheckCircle2,
  XCircle,
  Map,
  Store,
  SlidersHorizontal,
  Gift,
  Star,
} from "lucide";

import Alpine from "alpinejs";

import "./styles/main.css";
import { initDiscountTabs } from "./modules/discount.js";
import { registerAlpineData } from "./modules/alpine-data.js";
import { initQty } from "./modules/qty.js";

// ─── Icons ──────────────────────────────────────────────────────────────────

const nsIcons = {
  Menu, X, Search, ChevronDown, ChevronLeft, ChevronRight,
  ArrowLeft, ArrowRight,
  ShoppingCart, ShoppingBag, Heart, Package,
  User, LogIn, LogOut, LayoutDashboard, LayoutGrid,
  Truck, ShieldCheck, BadgeCheck, Headphones, CreditCard,
  Receipt, TicketPercent, RotateCcw, Lock,
  FileText, MessageSquare, Phone, Smartphone,
  Mail, MessageCircle, Clock, HelpCircle, Info,
  Minus, Plus, ImageOff, Layers, MapPin, MapPinned,
  Pencil, Check, CheckCircle2, XCircle, Map, Store,
  SlidersHorizontal,
  Gift,
  Star,
};

function refreshIcons(root = document) {
  // Converted SVGs retain data-lucide; never rebuild them on every refresh.
  root.querySelectorAll("[data-lucide]:not(svg)").forEach((element) => {
    const name = element.getAttribute("data-lucide");
    const key = name.replace(/(^|[-_\s]+)(\w)/g, (_, separator, letter) => letter.toUpperCase());
    const icon = nsIcons[key];
    if (!icon) return;
    const attrs = Object.fromEntries(Array.from(element.attributes, ({ name, value }) => [name, value]));
    attrs.class = ["lucide", `lucide-${name}`, attrs.class].filter(Boolean).join(" ");
    element.replaceWith(createElement(icon, { "stroke-width": 1.75, ...attrs }));
  });
}

window.lucide = {
  createIcons(options) {
    refreshIcons(options && options.root ? options.root : document);
  },
};

// ─── Swiper ──────────────────────────────────────────────────────────────────

// ─── Alpine ──────────────────────────────────────────────────────────────────

Alpine.data("nsHeader", () => ({
  mobileOpen: false,
  searchOpen: false,
  init() {
    let returnFocus = null;
    this.$watch("mobileOpen", (open) => {
      document.body.classList.toggle("ns-drawer-open", !!open);
      if (open) {
        returnFocus = document.activeElement;
        this.$nextTick(() => {
          refreshIcons();
          this.$el.querySelector(".ns-drawer-close")?.focus();
        });
      } else {
        returnFocus?.focus();
      }
    });
  },
  trapMobile(event) {
    if (!this.mobileOpen || event.key !== "Tab") return;
    const items = Array.from(this.$el.querySelectorAll('.ns-drawer a[href], .ns-drawer button:not([disabled])'))
      .filter((el) => el.getClientRects().length);
    const first = items[0], last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
  },
  openMobile() { this.mobileOpen = true; },
  closeMobile() { this.mobileOpen = false; },
  toggleSearch() {
    this.searchOpen = !this.searchOpen;
    if (this.searchOpen) {
      this.$nextTick(() => {
        const input = this.$refs && this.$refs.searchInput;
        if (input) input.focus();
      });
    }
  },
  closeSearch() { this.searchOpen = false; },
}));

registerAlpineData(Alpine, refreshIcons);
window.Alpine = Alpine;

document.addEventListener("alpine:initialized", () => {
  refreshIcons();
});

function boot() {
  const pathname = window.location.pathname;
  const section = pathname === "/" ? "home"
    : /^\/(products|search)\//.test(pathname) ? "catalog"
    : pathname.startsWith("/wishlist/") ? "wishlist"
    : pathname.startsWith("/cart/") ? "cart"
    : /^\/(dashboard|profile|orders|addresses|comments|invoices|downloads|subscriptions|login|register)\//.test(pathname) ? "account" : null;
  document.querySelector(`.ns-mobile-nav [data-mobile-section="${section}"]`)?.setAttribute("aria-current", "page");
  const activeAccountLink = document.querySelector(".ns-account-nav a.is-active");
  if (activeAccountLink) {
    activeAccountLink.setAttribute("aria-current", "page");
    const nav = activeAccountLink.closest(".ns-account-nav");
    // Scroll only the horizontal menu; never move the page on first paint.
    if (nav.scrollWidth > nav.clientWidth) nav.scrollLeft = activeAccountLink.offsetLeft - nav.offsetLeft - (nav.clientWidth - activeAccountLink.offsetWidth) / 2;
  }
  refreshIcons();
  if (document.querySelector("[data-ns-hero] .swiper-slide, [data-ns-carousel] .swiper-slide")) {
    import("./modules/carousels.js").then(({ initCarousels }) => initCarousels())
      .catch((error) => console.error("[NextShop] carousels", error));
  }
  initDiscountTabs();
  if (!document.documentElement.__nsAlpineStarted) {
    document.documentElement.__nsAlpineStarted = true;
    Alpine.start();
  }
  initQty();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}

window.NextShopTheme = { refreshIcons };

