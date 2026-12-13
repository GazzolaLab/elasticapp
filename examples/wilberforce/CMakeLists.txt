add_elastica_example(example_wilberforce main.cpp)

target_link_libraries(example_wilberforce
        PRIVATE
        Simulator
        Systems
        Utilities
        Materials
        ElasticaFlags
        )
