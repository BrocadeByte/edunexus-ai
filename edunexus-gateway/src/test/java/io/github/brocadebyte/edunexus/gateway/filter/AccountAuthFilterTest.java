package io.github.brocadebyte.edunexus.gateway.filter;

import io.github.brocadebyte.edunexus.gateway.config.AuthProperties;
import org.junit.jupiter.api.Test;

import java.util.LinkedHashSet;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class AccountAuthFilterTest {

    @Test
    void shouldSupportPathOnlyAndMethodSpecificExcludePatterns() {
        AuthProperties properties = new AuthProperties();
        properties.setExcludePath(new LinkedHashSet<>(Set.of("/public/**", "POST:/accounts/login")));
        AccountAuthFilter filter = new AccountAuthFilter(null, properties);

        assertTrue(filter.isExcludePath("GET", "/public/courses"));
        assertTrue(filter.isExcludePath("POST", "/accounts/login"));
        assertFalse(filter.isExcludePath("GET", "/accounts/login"));
        assertFalse(filter.isExcludePath("GET", "/private/profile"));
    }
}
