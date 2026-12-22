package io.github.brocadebyte.edunexus.pay.third;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

@Data
@Component
@ConfigurationProperties(prefix = "edunexus.pay")
public class CommonPayProperties {
    private String notifyHost;
}
