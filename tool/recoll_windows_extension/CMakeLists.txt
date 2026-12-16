cmake_minimum_required(VERSION 3.25)
project(recoll_python_extension LANGUAGES CXX)

if(NOT DEFINED RECOLL_SOURCE_DIR OR NOT IS_DIRECTORY "${RECOLL_SOURCE_DIR}")
    message(FATAL_ERROR "RECOLL_SOURCE_DIR must point to the Recoll src directory")
endif()
if(NOT DEFINED RECOLL_LIBRARY OR NOT EXISTS "${RECOLL_LIBRARY}")
    message(FATAL_ERROR "RECOLL_LIBRARY must point to the qmake-built recoll.lib")
endif()
if(NOT DEFINED RECOLL_DATADIR)
    message(FATAL_ERROR "RECOLL_DATADIR is required")
endif()

find_package(Python3 REQUIRED COMPONENTS Interpreter Development.Module)
find_package(LibXml2 REQUIRED)
find_package(LibXslt REQUIRED)
find_package(Iconv REQUIRED)
find_package(ZLIB REQUIRED)
find_package(Xapian REQUIRED)

add_library(recoll_static STATIC IMPORTED GLOBAL)
set_target_properties(recoll_static PROPERTIES IMPORTED_LOCATION "${RECOLL_LIBRARY}")

Python3_add_library(_recoll MODULE WITH_SOABI
    "${RECOLL_SOURCE_DIR}/python/recoll/pyrclextract.cpp"
    "${RECOLL_SOURCE_DIR}/python/recoll/pyrecoll.cpp"
    "${RECOLL_SOURCE_DIR}/python/recoll/pyresultstore.cpp"
)
target_compile_features(_recoll PRIVATE cxx_std_20)
target_compile_definitions(_recoll PRIVATE
    RECOLL_DATADIR="${RECOLL_DATADIR}"
    __WIN32__=1
    USING_STATIC_LIBICONV
    LIBXML_STATIC
    LIBXSLT_STATIC
)
target_include_directories(_recoll PRIVATE
    "${RECOLL_SOURCE_DIR}/common"
    "${RECOLL_SOURCE_DIR}/index"
    "${RECOLL_SOURCE_DIR}/internfile"
    "${RECOLL_SOURCE_DIR}/query"
    "${RECOLL_SOURCE_DIR}/rcldb"
    "${RECOLL_SOURCE_DIR}/utils"
    "${RECOLL_SOURCE_DIR}/xaposix"
    "${XAPIAN_INCLUDE_DIR}"
)
target_link_libraries(_recoll PRIVATE
    recoll_static
    ${XAPIAN_LIBRARIES}
    LibXslt::LibXslt
    LibXml2::LibXml2
    Iconv::Iconv
    ZLIB::ZLIB
    rpcrt4
    ws2_32
    shlwapi
    shell32
    psapi
    user32
    kernel32
)

set_target_properties(_recoll PROPERTIES
    LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/package/recoll"
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/package/recoll"
)
