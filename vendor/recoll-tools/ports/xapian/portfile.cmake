set(VERSION "1.4.26")
set(ARCHIVE "${CMAKE_CURRENT_LIST_DIR}/../../sources/xapian-core-${VERSION}.tar.xz")

if(NOT EXISTS "${ARCHIVE}")
    message(FATAL_ERROR "Vendored Xapian source archive is missing: ${ARCHIVE}")
endif()

vcpkg_extract_source_archive(
    SOURCE_PATH
    ARCHIVE "${ARCHIVE}"
    PATCHES
        configure.diff
        msvc-no-debug.diff
)

set(OPTIONS "")
if(VCPKG_TARGET_ARCHITECTURE STREQUAL "arm64")
    list(APPEND OPTIONS
        ac_cv_have_decl___popcnt=no
        ac_cv_have_decl___popcnt64=no
    )
endif()

vcpkg_configure_make(
    SOURCE_PATH "${SOURCE_PATH}"
    AUTOCONFIG
    USE_WRAPPERS
    OPTIONS ${OPTIONS}
)

vcpkg_install_make()
vcpkg_fixup_pkgconfig()
vcpkg_cmake_config_fixup(CONFIG_PATH lib/cmake/xapian)

if(NOT VCPKG_TARGET_IS_WINDOWS OR VCPKG_TARGET_IS_MINGW)
    vcpkg_replace_string(
        "${CURRENT_PACKAGES_DIR}/tools/${PORT}/bin/xapian-config"
        "\"${CURRENT_INSTALLED_DIR}\""
        "`dirname $0`/../../.."
    )
    if(NOT VCPKG_BUILD_TYPE)
        vcpkg_replace_string(
            "${CURRENT_PACKAGES_DIR}/tools/${PORT}/debug/bin/xapian-config"
            "\"${CURRENT_INSTALLED_DIR}/debug\""
            "`dirname $0`/../../../../debug"
        )
    endif()
endif()

file(REMOVE_RECURSE "${CURRENT_PACKAGES_DIR}/debug/share")
vcpkg_install_copyright(FILE_LIST "${SOURCE_PATH}/COPYING")
