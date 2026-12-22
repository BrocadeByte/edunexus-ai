package io.github.brocadebyte.edunexus.pay.sdk.config;


import org.springframework.cloud.openfeign.EnableFeignClients;
import org.springframework.context.annotation.Configuration;

@Configuration
@EnableFeignClients(basePackages = "io.github.brocadebyte.edunexus.pay.sdk.client")
public class PayApiImportConfiguration {

}